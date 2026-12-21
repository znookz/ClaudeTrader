"""demo 口座向けの執行 bot。H4 の確定足ごとに 1 ステップ処理する。
既定は dry-run（判断とログのみ）。注文は --send-orders を付けたときだけ。
実行: python -m tools.execution.bot [--once] [--send-orders] [--smoke-test]"""
import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from tools.analysis.config import load_analysis_config
from tools.analysis.report import analyze_volatility
from tools.backtest.config import load_backtest_config
from tools.backtest.engine import REASON_FLAT
from tools.backtest.protocol import PROFILE_INTRADAY, intraday_masks, load_event_times, params_hash
from tools.console import use_utf8_output
from tools.data.config import load_market_config
from tools.data.fetch import connect, load_env
from tools.news.config import load_events_config
from tools.news.event_calendar import assess_event_risk, load_events
from tools.report.daily import load_report_config
from tools.risk.config import load_risk_config
from tools.risk.manager import (
    TradeRequest, apply_closed_trade, evaluate, load_state, register_open, save_state,
    start_new_day, start_new_week,
)
from tools.strategy.base import ENTRY_LIMIT, ENTRY_MARKET, validate_signals
from tools.strategy.loader import load_params, load_strategy

from .broker import Broker, MT5Broker
from .config import Paths, load_execution_config, resolve_paths
from .journal import append_trade, load_json, log_event, save_json
from .smoke import run_smoke
from .safety import ExecutionBlocked, check_backtest_gate, check_mode, is_halted

SOURCE_DEMO = "demo"
SECONDS_PER_MINUTE = 60
DEFAULT_STATE = {"last_processed_bar": None, "open_trade": None, "pending_order": None, "last_day": None, "last_week": None}
RISK_REJECT = "risk_rejected"


@dataclass
class Context:
    broker: Broker
    module: object
    params: dict
    strategy: str
    symbol: str
    exec_cfg: dict
    risk_cfg: dict
    events_cfg: dict
    analysis_cfg: dict
    display_tz: str
    paths: Paths
    send_orders: bool


def _update_calendar_boundaries(ctx: Context, state: dict, risk_state, now: datetime) -> None:
    local = now.astimezone(ZoneInfo(ctx.display_tz))
    day = local.date().isoformat()
    iso = local.isocalendar()
    week = f"{iso.year}-W{iso.week:02d}"
    if state["last_day"] != day:
        start_new_day(risk_state)
        state["last_day"] = day
    if state["last_week"] != week:
        start_new_week(risk_state)
        state["last_week"] = week


def _reconcile_closed(ctx: Context, state: dict, risk_state, log) -> None:
    """記録上は建玉があるのに口座から消えていたら、決済済みとして trades.csv に記録しリスク状態を更新する。"""
    trade = state["open_trade"]
    if not trade:
        return
    still_open = any(p.id == trade["position_id"] for p in ctx.broker.open_positions(ctx.symbol, ctx.exec_cfg["run"]["magic"]))
    if still_open:
        return
    summary = ctx.broker.closed_deal_summary(trade["position_id"])
    if summary is None:
        log("closed_but_history_missing", position_id=trade["position_id"])
        return

    pnl = summary.profit + summary.swap + summary.commission
    risk_money = trade["risk_money"]
    reason = trade.get("closing_reason") or ("signal" if trade.get("closing_by_signal") else summary.exit_reason)
    cost_r = trade["entry_spread_price"] / trade["stop_distance"] - (summary.swap + summary.commission) / risk_money
    append_trade(ctx.paths.trades_csv, {
        "entry_time": summary.entry_time.isoformat(), "exit_time": summary.exit_time.isoformat(),
        "side": trade["side"], "entry_price": summary.entry_price, "exit_price": summary.exit_price,
        "stop_distance": trade["stop_distance"], "net_r": round(pnl / risk_money, 4), "cost_r": round(cost_r, 4),
        "exit_reason": reason, "entry_reason": trade["entry_reason"], "symbol": ctx.symbol,
        "strategy": ctx.strategy, "source": SOURCE_DEMO, "context": trade["context"], "pnl": round(pnl, 2),
    })
    apply_closed_trade(risk_state, pnl, risk_money)
    state["open_trade"] = None
    log("trade_closed", position_id=trade["position_id"], pnl=round(pnl, 2), exit_reason=reason)


def _handle_exit(ctx: Context, state: dict, position, row, log) -> None:
    wants_exit = bool(row["exit_long"] if position.side == 1 else row["exit_short"])
    if not wants_exit:
        return
    if not ctx.send_orders:
        log("dry_run_would_close", position_id=position.id)
        return
    result = ctx.broker.close_position(position, ctx.exec_cfg["orders"]["max_deviation_points"])
    log("close_sent", position_id=position.id, ok=result.ok, message=result.message)
    if result.ok and state["open_trade"]:
        state["open_trade"]["closing_by_signal"] = True


def _unsupported_signal(row) -> str | None:
    """bot がまだ実装していない注文指定。黙って無視すると backtest と別の取引になるので、入らずに理由を残す。"""
    if row.get("entry_type", ENTRY_MARKET) not in (ENTRY_MARKET, ENTRY_LIMIT):
        return f"entry_type={row.get('entry_type')}"
    if pd.notna(row.get("max_hold_bars", np.nan)):
        return "max_hold_bars"
    return None


def _cancel_pending(ctx: Context, state: dict, log, why: str) -> bool:
    pend = state.get("pending_order")
    if not pend:
        return True
    result = ctx.broker.cancel_order(pend["order_id"])
    log("pending_cancel_sent", order_id=pend["order_id"], why=why, ok=result.ok, message=result.message)
    if result.ok:
        state["pending_order"] = None
    return result.ok


def _reconcile_pending(ctx: Context, state: dict, risk_state, log) -> None:
    """待機中の指値が、まだ有効 / 約定した / 期限切れ・取消のどれかを確認する。約定したらリスク状態に建玉を登録する。"""
    pend = state.get("pending_order")
    if not pend:
        return
    run = ctx.exec_cfg["run"]
    if any(o.id == pend["order_id"] for o in ctx.broker.pending_orders(ctx.symbol, run["magic"])):
        return
    positions = ctx.broker.open_positions(ctx.symbol, run["magic"])
    position_id = None
    if any(p.id == pend["order_id"] for p in positions):
        position_id = pend["order_id"]
    elif ctx.broker.closed_deal_summary(pend["order_id"]) is not None:
        position_id = pend["order_id"]  # 約定して、次の poll までに stop / 利確で決済済み
    elif positions:
        position_id = max(positions, key=lambda p: p.open_time).id  # position id が order ticket と違う場合の保険
        log("fill_id_mismatch", order_id=pend["order_id"], position_id=position_id)
    if position_id is None:
        log("pending_gone", order_id=pend["order_id"], reason="expired_or_cancelled")
        state["pending_order"] = None
        return
    register_open(risk_state, pend["risk_money"])
    state["open_trade"] = {
        "position_id": position_id, "side": pend["side"], "risk_money": pend["risk_money"],
        "stop_distance": pend["stop_distance"], "entry_spread_price": pend["entry_spread_price"],
        "entry_reason": pend["entry_reason"], "context": pend["context"], "closing_by_signal": False,
    }
    state["pending_order"] = None
    log("limit_filled", order_id=pend["order_id"], position_id=position_id)


def _enforce_session(ctx: Context, state: dict, now: datetime, log) -> None:
    """day trading の時間ルール（backtest と同じ関数）: 引け・指標前は全決済、指標前後は待機注文を取り消す。"""
    if not ctx.send_orders or ctx.params.get("profile") != PROFILE_INTRADAY:
        return
    event_times = load_event_times(ctx.paths.events_json, ctx.events_cfg)
    blocked, flat = intraday_masks(pd.Series([pd.Timestamp(now)]), event_times, ctx.params["intraday"])
    if flat[0]:
        for position in ctx.broker.open_positions(ctx.symbol, ctx.exec_cfg["run"]["magic"]):
            result = ctx.broker.close_position(position, ctx.exec_cfg["orders"]["max_deviation_points"])
            log("flat_close_sent", position_id=position.id, ok=result.ok, message=result.message)
            if result.ok and state["open_trade"]:
                state["open_trade"]["closing_reason"] = REASON_FLAT
    if flat[0] or blocked[0]:
        _cancel_pending(ctx, state, log, "flat" if flat[0] else "news_blackout")


def _try_entry(ctx: Context, state: dict, risk_state, d1, h4, row, bar_close: pd.Timestamp, now: datetime, log) -> None:
    side = 1 if row["enter_long"] else -1 if row["enter_short"] else 0
    if not side:
        return
    run = ctx.exec_cfg["run"]
    age = now - bar_close.to_pydatetime()
    if age > timedelta(minutes=run["max_signal_age_minutes"]):
        log("signal_stale", age_minutes=round(age.total_seconds() / SECONDS_PER_MINUTE, 1))
        return
    if is_halted(ctx.paths.halt_file):
        log("blocked_halt_file")
        return
    unsupported = _unsupported_signal(row)
    if unsupported:
        log("blocked_unsupported_signal", what=unsupported)
        return

    events = load_events(ctx.paths.events_json)
    if events is None and run["require_event_calendar"]:
        log("blocked_no_event_calendar")
        return
    event_risk = assess_event_risk(events, now, ctx.events_cfg)["event_risk"] if events is not None else "clear"

    info = ctx.broker.symbol_info(ctx.symbol)
    quote = ctx.broker.quote(ctx.symbol)
    is_limit = row.get("entry_type", ENTRY_MARKET) == ENTRY_LIMIT
    stop_distance = float(row["stop_distance"])
    # backtest と同じ基準: limit は指値が基準価格、stop_price があれば絶対価格を優先
    base = float(row["entry_price"]) if is_limit else (quote.ask if side == 1 else quote.bid)
    abs_stop = row.get("stop_price", np.nan)
    stop_price = float(abs_stop) if pd.notna(abs_stop) else base - side * stop_distance
    stop_distance = (base - stop_price) * side
    tp_dist = row.get("take_profit_distance", np.nan)
    tp_price = base + side * float(tp_dist) if pd.notna(tp_dist) else None
    if stop_distance <= 0:
        log("blocked_stop_wrong_side", base=base, stop_price=stop_price)
        return
    if stop_distance < info.get("trade_stops_level", 0) * info["point"]:
        log("blocked_stop_inside_broker_min", stop_distance=stop_distance)
        return
    if is_limit:
        market = quote.ask if side == 1 else quote.bid
        if (market - base) * side <= info.get("trade_stops_level", 0) * info["point"]:
            log("blocked_limit_not_below_market", level=base, market=market)  # 指値がすでに市場価格を通過 / 近すぎる
            return

    regime = analyze_volatility(d1, h4, ctx.analysis_cfg["volatility"])["regime"]
    median_spread = float(h4["spread"].tail(ctx.risk_cfg["spread"]["lookback_bars"]).median())
    request = TradeRequest(
        symbol=ctx.symbol, side=side, price=base, stop_distance=stop_distance, spread_points=quote.spread_points,
        median_spread_points=median_spread, event_risk=event_risk, volatility_regime=regime,
    )
    decision = evaluate(request, risk_state, info, ctx.risk_cfg)
    log(RISK_REJECT if not decision.approved else "risk_approved", side=side, lots=decision.lots,
        risk_money=decision.risk_money, rejections=decision.rejections, warnings=decision.warnings)
    if not decision.approved:
        return
    if not ctx.send_orders:
        log("dry_run_would_order", side=side, lots=decision.lots, reason=row["entry_reason"],
            entry_type=ENTRY_LIMIT if is_limit else ENTRY_MARKET, base=base, stop_price=stop_price, tp_price=tp_price)
        return

    comment = f"{ctx.exec_cfg['orders']['comment_prefix']}:{ctx.strategy}"
    context = f"event_risk={event_risk}; vol_regime={regime}; spread={quote.spread_points:g}pt"
    trade = {
        "side": side, "risk_money": decision.risk_money, "stop_distance": stop_distance,
        "entry_spread_price": quote.spread_points * info["point"], "entry_reason": row["entry_reason"], "context": context,
    }
    if is_limit:
        _place_limit(ctx, state, row, bar_close, side, decision, base, stop_price, tp_price, comment, trade, log)
        return

    result = ctx.broker.market_order(
        ctx.symbol, side, decision.lots, stop_price, comment, run["magic"], ctx.exec_cfg["orders"]["max_deviation_points"], tp_price,
    )
    log("order_sent", ok=result.ok, message=result.message, side=side, lots=decision.lots, stop_price=stop_price, tp_price=tp_price)
    if not result.ok or result.position_id is None:
        return
    register_open(risk_state, decision.risk_money)
    state["open_trade"] = {**trade, "position_id": result.position_id, "closing_by_signal": False}


def _place_limit(ctx: Context, state: dict, row, bar_close, side, decision, level, stop_price, tp_price, comment, trade, log) -> None:
    """指値を置く。有効期限は backtest と同じ（判断 bar の次から entry_expiry_bars 本分）。新しい signal は古い待機注文を置き換える。"""
    tf, hours = ctx.params["timeframes"], ctx.params["timeframe_hours"]
    expiry = bar_close + pd.Timedelta(hours=hours[tf["signal"]] * int(row["entry_expiry_bars"]))
    if not _cancel_pending(ctx, state, log, "replaced_by_new_signal"):
        return
    result = ctx.broker.place_limit_order(
        ctx.symbol, side, decision.lots, level, stop_price, tp_price, expiry.to_pydatetime(), comment, ctx.exec_cfg["run"]["magic"],
    )
    log("limit_order_sent", ok=result.ok, message=result.message, order_id=result.order_id, side=side, lots=decision.lots,
        level=level, stop_price=stop_price, tp_price=tp_price, expiry=expiry.isoformat())
    if result.ok and result.order_id is not None:
        state["pending_order"] = {**trade, "order_id": result.order_id, "level": level, "expiry": expiry.isoformat()}


def run_step(ctx: Context, now: datetime) -> list[dict]:
    """1 ステップ。新しい確定 H4 足がなければ何もしない。"""
    paths, run = ctx.paths, ctx.exec_cfg["run"]
    first_run = not paths.risk_state.exists()
    state = {**DEFAULT_STATE, **load_json(paths.bot_state, DEFAULT_STATE)}
    risk_state = load_state(paths.risk_state, ctx.risk_cfg)
    events: list[dict] = []

    def log(name: str, **details) -> None:
        events.append(log_event(paths.event_log, name, **details))

    peak_before = risk_state.peak_equity
    _reconcile_pending(ctx, state, risk_state, log)
    _reconcile_closed(ctx, state, risk_state, log)
    equity = ctx.broker.equity()
    risk_state.equity = equity
    risk_state.peak_equity = equity if first_run else max(peak_before, equity)
    _update_calendar_boundaries(ctx, state, risk_state, now)
    _enforce_session(ctx, state, now, log)

    tf, hours = ctx.params["timeframes"], ctx.params["timeframe_hours"]
    d1 = ctx.broker.get_bars(ctx.symbol, tf["direction"], hours[tf["direction"]], now - timedelta(days=run["history_days_direction"]))
    h4 = ctx.broker.get_bars(ctx.symbol, tf["signal"], hours[tf["signal"]], now - timedelta(days=run["history_days_signal"]))
    last_bar = h4["time"].iloc[-1]

    if state["last_processed_bar"] != last_bar.isoformat():
        signals = ctx.module.generate_signals(d1, h4, ctx.params)
        errors = validate_signals(signals, h4)
        if errors:
            log("signal_contract_error", errors=errors)
        else:
            row = signals.iloc[-1]
            bar_close = last_bar + pd.Timedelta(hours=hours[tf["signal"]])
            positions = ctx.broker.open_positions(ctx.symbol, run["magic"])
            if positions:
                _handle_exit(ctx, state, positions[0], row, log)
            else:
                _try_entry(ctx, state, risk_state, d1, h4, row, bar_close, now, log)
            state["last_processed_bar"] = last_bar.isoformat()
            log("bar_processed", bar=last_bar.isoformat(), enter_long=bool(row["enter_long"]), enter_short=bool(row["enter_short"]))

    save_json(paths.bot_state, state)
    save_state(paths.risk_state, risk_state)
    return events


def build_context(strategy: str, symbol: str, send_orders: bool) -> tuple[Context, object]:
    exec_cfg, risk_cfg = load_execution_config(), load_risk_config()
    backtest_cfg, market = load_backtest_config(), load_market_config()
    load_env()
    mt5 = connect()
    broker = MT5Broker(mt5, market["broker"]["server_timezone"], exec_cfg["orders"]["filling_modes"])
    check_mode(exec_cfg, os.environ.get("TRADING_MODE"), broker.is_demo())

    params, module = load_params(strategy), load_strategy(strategy)
    paths = resolve_paths(exec_cfg, risk_cfg, backtest_cfg)
    if send_orders and exec_cfg["run"]["require_backtest_pass"]:
        check_backtest_gate(strategy, params_hash(params), paths.backtests_dir)

    ctx = Context(
        broker=broker, module=module, params=params, strategy=strategy, symbol=symbol, exec_cfg=exec_cfg,
        risk_cfg=risk_cfg, events_cfg=load_events_config(), analysis_cfg=load_analysis_config(),
        display_tz=load_report_config()["daily"]["display_timezone"], paths=paths, send_orders=send_orders,
    )
    return ctx, mt5


def reconnect_if_lost(mt5, event_log) -> bool:
    """MT5 ターミナル再起動などで接続が切れていたら再接続する（mt5 モジュールは同一なので broker はそのまま使える）。"""
    if mt5.account_info() is not None:
        return False
    try:
        mt5.shutdown()
        connect()
        log_event(event_log, "mt5_reconnected")
        return True
    except Exception as e:
        log_event(event_log, "mt5_reconnect_failed", error=f"{type(e).__name__}: {e}")
        return False


def main(argv: list[str]) -> int:
    use_utf8_output()
    exec_run = load_execution_config()["run"]
    p = argparse.ArgumentParser(description="demo 口座向け執行 bot")
    p.add_argument("--strategy", default=exec_run["strategy"])
    p.add_argument("--symbol", default=exec_run["symbol"])
    p.add_argument("--send-orders", action="store_true", help="実際に注文を出す（省略時は dry-run）")
    p.add_argument("--smoke-test", action="store_true", help="demo 口座で最小限の建玉→即決済を 1 回行い、注文経路を確認して終了")
    p.add_argument("--once", action="store_true", help="1 ステップだけ実行して終了")
    args = p.parse_args(argv)

    try:
        # smoke-test は戦略の backtest ゲートの対象外（戦略の注文ではない）。mode/demo の確認は build_context で行う
        ctx, mt5 = build_context(args.strategy, args.symbol, args.send_orders and not args.smoke_test)
    except ExecutionBlocked as e:
        print(f"[BLOCKED] {e}")
        return 2
    except RuntimeError as e:  # MT5 未起動・未ログインなど
        print(f"[ERROR] {e}")
        return 3

    if args.smoke_test:
        try:
            return run_smoke(ctx, datetime.now(timezone.utc))
        finally:
            mt5.shutdown()

    print(f"[START] {args.strategy} {args.symbol} {'注文あり(demo)' if args.send_orders else 'dry-run'}")
    try:
        while True:
            try:
                run_step(ctx, datetime.now(timezone.utc))
            except Exception as e:  # 1 回の失敗で止めない。ログに残して次の poll で再試行
                log_event(ctx.paths.event_log, "step_error", error=f"{type(e).__name__}: {e}")
                print(f"[ERROR] {type(e).__name__}: {e}")
                reconnect_if_lost(mt5, ctx.paths.event_log)
            if args.once:
                break
            time.sleep(ctx.exec_cfg["run"]["poll_seconds"])
    except KeyboardInterrupt:
        print("[STOP] 中断")
    finally:
        mt5.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
