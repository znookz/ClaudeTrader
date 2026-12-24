"""demo 口座向けの執行 bot。確定足ごとに 1 ステップ処理する。
複数の strategy を同時に動かせる（config/execution.toml [run].strategies、先頭ほど優先）。建玉と待機注文は全体で 1 つずつで、
どの strategy のものかを state・bot_log.jsonl・trades.csv・注文コメントに残す。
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
from tools.backtest.engine import REASON_FLAT, REASON_TIME
from tools.backtest.protocol import PROFILE_INTRADAY, intraday_masks, load_event_times, params_hash
from tools.console import use_utf8_output
from tools.data.config import load_market_config
from tools.data.fetch import connect, load_env
from tools.news.config import load_events_config
from tools.news.event_calendar import RISK_BLOCK, RISK_CAUTION, assess_event_risk, load_events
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
from .early_close import entries_blocked, must_be_flat
from .journal import append_trade, load_json, log_event, save_json
from .smoke import run_smoke
from .safety import ExecutionBlocked, check_backtest_gate, check_mode, is_halted

SOURCE_DEMO = "demo"
SECONDS_PER_MINUTE = 60
DEFAULT_STATE = {"last_processed_bars": {}, "open_trade": None, "pending_order": None, "last_day": None, "last_week": None}
RISK_REJECT = "risk_rejected"
MINUTES_PER_HOUR = 60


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


def order_comment(exec_cfg: dict, strategy: str) -> str:
    """注文コメント。長すぎると MT5 が注文ごと拒否するので、切り詰めずに起動時に止める（strategy 名が欠けると照合できない）。"""
    comment, limit = f"{exec_cfg['orders']['comment_prefix']}:{strategy}", exec_cfg["orders"]["max_comment_length"]
    if len(comment) > limit:
        raise ExecutionBlocked(f"注文コメントが長すぎる（{len(comment)} > {limit} 文字）: {comment}")
    return comment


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
        "strategy": trade.get("strategy", ctx.strategy), "source": SOURCE_DEMO, "context": trade["context"], "pnl": round(pnl, 2),
    })
    apply_closed_trade(risk_state, pnl, risk_money)
    state["open_trade"] = None
    log("trade_closed", strategy=trade.get("strategy", ctx.strategy), position_id=trade["position_id"], pnl=round(pnl, 2),
        net_r=round(pnl / risk_money, 3), exit_reason=reason, entry_reason=trade["entry_reason"])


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
    if pd.notna(row.get("max_hold_bars", np.nan)) and row.get("entry_type", ENTRY_MARKET) != ENTRY_MARKET:
        return "max_hold_bars with a pending order"  # 約定時刻から数える必要があり未実装
    return None


def _cancel_pending(ctx: Context, state: dict, log, why: str) -> bool:
    pend = state.get("pending_order")
    if not pend:
        return True
    result = ctx.broker.cancel_order(pend["order_id"])
    log("pending_cancel_sent", strategy=pend.get("strategy"), order_id=pend["order_id"], why=why, ok=result.ok, message=result.message)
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
        log("pending_gone", strategy=pend.get("strategy"), order_id=pend["order_id"], reason="expired_or_cancelled")
        state["pending_order"] = None
        return
    register_open(risk_state, pend["risk_money"])
    state["open_trade"] = {
        "strategy": pend.get("strategy", ctx.strategy), "position_id": position_id, "side": pend["side"], "risk_money": pend["risk_money"],
        "stop_distance": pend["stop_distance"], "entry_spread_price": pend["entry_spread_price"],
        "entry_reason": pend["entry_reason"], "context": pend["context"], "closing_by_signal": False,
    }
    state["pending_order"] = None
    log("limit_filled", strategy=pend.get("strategy"), order_id=pend["order_id"], position_id=position_id)


def _owners(ctxs: list[Context], record: dict | None) -> list[Context]:
    """建玉 / 待機注文を出した strategy。不明（記録なし・設定から外れた）なら全 strategy の規則をかける（安全側）。"""
    name = (record or {}).get("strategy")
    return [c for c in ctxs if c.strategy == name] or ctxs


def _enforce_session(ctxs: list[Context], state: dict, now: datetime, log) -> None:
    """day trading の時間ルール（backtest と同じ関数）: 引け・指標前は全決済、指標前後は待機注文を取り消す。
    規則は建玉 / 待機注文を出した strategy のものを使う。保有時間の上限（max_hold_bars）もここで決済する。"""
    ctx = ctxs[0]
    if not ctx.send_orders:
        return
    event_times = load_event_times(ctx.paths.events_json, ctx.events_cfg)

    def masks(c: Context) -> tuple[bool, bool]:
        if c.params.get("profile") != PROFILE_INTRADAY:
            return False, False
        blocked, flat = intraday_masks(pd.Series([pd.Timestamp(now)]), event_times, c.params["intraday"])
        return bool(blocked[0]), bool(flat[0])

    trade = state["open_trade"]
    close_after = (trade or {}).get("close_after")
    reason = None
    if must_be_flat(now.timestamp()) or any(masks(c)[1] for c in _owners(ctxs, trade)):
        reason = REASON_FLAT
    elif close_after and pd.Timestamp(now) >= pd.Timestamp(close_after):
        reason = REASON_TIME
    if reason:
        for position in ctx.broker.open_positions(ctx.symbol, ctx.exec_cfg["run"]["magic"]):
            result = ctx.broker.close_position(position, ctx.exec_cfg["orders"]["max_deviation_points"])
            log(f"{reason}_close_sent", strategy=(trade or {}).get("strategy"), position_id=position.id, ok=result.ok, message=result.message)
            if result.ok and trade:
                trade["closing_reason"] = reason
    if state.get("pending_order"):
        owner_masks = [masks(c) for c in _owners(ctxs, state["pending_order"])]
        if entries_blocked(now.timestamp()) or any(blocked or flat for blocked, flat in owner_masks):
            _cancel_pending(ctx, state, log, "flat" if any(flat for _, flat in owner_masks) else "news_blackout")


def _event_risk(ctx: Context, events, now: datetime) -> str:
    """指標リスク。発表後に入る戦略（params の trades_news）だけ、ユーザーが [news_trading] で許可していれば、
    発表『後』の blackout を戦略自身の待ち時間まで短くする。発表前の blackout は短くしない。許可時も caution（リスク縮小）扱い。"""
    risk = assess_event_risk(events, now, ctx.events_cfg)["event_risk"]
    allowed = ctx.exec_cfg.get("news_trading", {}).get("allow_post_release_entry", False)
    if risk != RISK_BLOCK or not allowed or not ctx.params.get("trades_news"):
        return risk
    after_hours = ctx.params["intraday"]["news_block_after_min"] / MINUTES_PER_HOUR
    narrowed = {**ctx.events_cfg, "calendar": {**ctx.events_cfg["calendar"], "blackout_after_hours": after_hours}}
    return RISK_BLOCK if assess_event_risk(events, now, narrowed)["event_risk"] == RISK_BLOCK else RISK_CAUTION


def _may_replace_pending(ctx: Context, ctxs: list[Context], state: dict) -> bool:
    """待機注文は 1 つだけ。同じ strategy の新しい signal か、優先順位が高い strategy だけが置き換えられる。"""
    names = [c.strategy for c in ctxs]
    owner = (state.get("pending_order") or {}).get("strategy")
    return owner not in names or names.index(ctx.strategy) <= names.index(owner)


def _try_entry(ctx: Context, ctxs: list[Context], state: dict, risk_state, d1, h4, row, bar_close: pd.Timestamp, now: datetime, log) -> None:
    side = 1 if row["enter_long"] else -1 if row["enter_short"] else 0
    if not side:
        return
    run = ctx.exec_cfg["run"]
    age = now - bar_close.to_pydatetime()
    if age > timedelta(minutes=min(run["max_signal_age_minutes"], ctx.params.get("max_signal_age_minutes", run["max_signal_age_minutes"]))):
        log("signal_stale", age_minutes=round(age.total_seconds() / SECONDS_PER_MINUTE, 1))
        return
    if is_halted(ctx.paths.halt_file):
        log("blocked_halt_file")
        return
    if entries_blocked(now.timestamp()):
        log("blocked_early_close")
        return
    unsupported = _unsupported_signal(row)
    if unsupported:
        log("blocked_unsupported_signal", what=unsupported)
        return
    if not _may_replace_pending(ctx, ctxs, state):
        log("blocked_other_strategy_pending", pending_strategy=state["pending_order"]["strategy"], side=side, reason=row["entry_reason"])
        return

    events = load_events(ctx.paths.events_json)
    if events is None and run["require_event_calendar"]:
        log("blocked_no_event_calendar")
        return
    event_risk = _event_risk(ctx, events, now) if events is not None else "clear"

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
        risk_money=decision.risk_money, rejections=decision.rejections, warnings=decision.warnings, reason=row["entry_reason"])
    if not decision.approved:
        return
    if not ctx.send_orders:
        log("dry_run_would_order", side=side, lots=decision.lots, reason=row["entry_reason"],
            entry_type=ENTRY_LIMIT if is_limit else ENTRY_MARKET, base=base, stop_price=stop_price, tp_price=tp_price)
        return

    comment = order_comment(ctx.exec_cfg, ctx.strategy)
    context = f"event_risk={event_risk}; vol_regime={regime}; spread={quote.spread_points:g}pt"
    trade = {
        "strategy": ctx.strategy, "side": side, "risk_money": decision.risk_money, "stop_distance": stop_distance,
        "entry_spread_price": quote.spread_points * info["point"], "entry_reason": row["entry_reason"], "context": context,
    }
    if is_limit:
        _place_limit(ctx, state, row, bar_close, side, decision, base, stop_price, tp_price, comment, trade, log)
        return

    if not _cancel_pending(ctx, state, log, "replaced_by_market_entry"):  # 残すと建玉が 2 つになり得る
        return
    result = ctx.broker.market_order(
        ctx.symbol, side, decision.lots, stop_price, comment, run["magic"], ctx.exec_cfg["orders"]["max_deviation_points"], tp_price,
    )
    log("order_sent", ok=result.ok, message=result.message, side=side, lots=decision.lots, stop_price=stop_price, tp_price=tp_price,
        position_id=result.position_id, reason=row["entry_reason"])
    if not result.ok or result.position_id is None:
        return
    register_open(risk_state, decision.risk_money)
    max_hold = row.get("max_hold_bars", np.nan)
    signal_hours = ctx.params["timeframe_hours"][ctx.params["timeframes"]["signal"]]
    close_after = (bar_close + pd.Timedelta(hours=signal_hours * int(max_hold))).isoformat() if pd.notna(max_hold) else None
    state["open_trade"] = {**trade, "position_id": result.position_id, "closing_by_signal": False, "close_after": close_after}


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
        level=level, stop_price=stop_price, tp_price=tp_price, expiry=expiry.isoformat(), reason=row["entry_reason"])
    if result.ok and result.order_id is not None:
        state["pending_order"] = {**trade, "order_id": result.order_id, "level": level, "expiry": expiry.isoformat()}


def _process_strategy(ctx: Context, ctxs: list[Context], state: dict, risk_state, bars, now: datetime, log) -> None:
    """1 つの strategy について、新しい確定足があれば signal を計算して決済・エントリーを判断する。"""
    tf, hours = ctx.params["timeframes"], ctx.params["timeframe_hours"]
    d1, h4 = bars(tf["direction"], hours, "history_days_direction"), bars(tf["signal"], hours, "history_days_signal")
    last_bar = h4["time"].iloc[-1]
    if state["last_processed_bars"].get(ctx.strategy) == last_bar.isoformat():
        return
    signals = ctx.module.generate_signals(d1, h4, ctx.params)
    errors = validate_signals(signals, h4)
    if errors:
        log("signal_contract_error", errors=errors)
        return
    row = signals.iloc[-1]
    bar_close = last_bar + pd.Timedelta(hours=hours[tf["signal"]])
    positions = ctx.broker.open_positions(ctx.symbol, ctx.exec_cfg["run"]["magic"])
    if positions:
        if ctx in _owners(ctxs, state["open_trade"]):
            _handle_exit(ctx, state, positions[0], row, log)
        if row["enter_long"] or row["enter_short"]:
            log("skipped_position_open", side=1 if row["enter_long"] else -1, held_by=(state["open_trade"] or {}).get("strategy"), reason=row["entry_reason"])
    else:
        _try_entry(ctx, ctxs, state, risk_state, d1, h4, row, bar_close, now, log)
    state["last_processed_bars"][ctx.strategy] = last_bar.isoformat()
    log("bar_processed", bar=last_bar.isoformat(), enter_long=bool(row["enter_long"]), enter_short=bool(row["enter_short"]))


def run_step(contexts: Context | list[Context], now: datetime) -> list[dict]:
    """1 ステップ。口座の照合と時間ルールを 1 回行ってから、strategy を優先順に処理する（broker・paths・設定は全 Context で共通）。"""
    ctxs = contexts if isinstance(contexts, list) else [contexts]
    ctx = ctxs[0]
    paths, run = ctx.paths, ctx.exec_cfg["run"]
    first_run = not paths.risk_state.exists()
    state = {**DEFAULT_STATE, "last_processed_bars": {}, **load_json(paths.bot_state, {})}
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
    _enforce_session(ctxs, state, now, log)

    cache: dict[str, pd.DataFrame] = {}

    def bars(timeframe: str, hours: dict, history_key: str) -> pd.DataFrame:
        key = (timeframe, history_key)
        if key not in cache:
            cache[key] = ctx.broker.get_bars(ctx.symbol, timeframe, hours[timeframe], now - timedelta(days=run[history_key]))
        return cache[key]

    failures = []
    for c in ctxs:
        def strategy_log(name: str, _strategy=c.strategy, **details) -> None:
            log(name, **{"strategy": _strategy, **details})
        try:
            _process_strategy(c, ctxs, state, risk_state, bars, now, strategy_log)
        except Exception as e:  # 1 つの strategy の失敗で他を止めない。state 保存後に投げ直して再接続判定に回す
            strategy_log("strategy_error", error=f"{type(e).__name__}: {e}")
            failures.append(e)

    save_json(paths.bot_state, state)
    save_state(paths.risk_state, risk_state)
    if failures:
        raise failures[0]
    return events


def build_contexts(strategies: list[str], symbol: str, send_orders: bool) -> tuple[list[Context], object]:
    if not strategies or len(set(strategies)) != len(strategies):
        raise ExecutionBlocked(f"strategies が空か重複している: {strategies}")
    exec_cfg, risk_cfg = load_execution_config(), load_risk_config()
    for strategy in strategies:
        order_comment(exec_cfg, strategy)
    backtest_cfg, market = load_backtest_config(), load_market_config()
    load_env()
    mt5 = connect()
    broker = MT5Broker(mt5, market["broker"]["server_timezone"], exec_cfg["orders"]["filling_modes"])
    check_mode(exec_cfg, os.environ.get("TRADING_MODE"), broker.is_demo())

    paths = resolve_paths(exec_cfg, risk_cfg, backtest_cfg)
    ctxs = []
    for strategy in strategies:
        params, module = load_params(strategy), load_strategy(strategy)
        if send_orders and exec_cfg["run"]["require_backtest_pass"]:
            check_backtest_gate(strategy, params_hash(params), paths.backtests_dir)
        ctxs.append(Context(
            broker=broker, module=module, params=params, strategy=strategy, symbol=symbol, exec_cfg=exec_cfg,
            risk_cfg=risk_cfg, events_cfg=load_events_config(), analysis_cfg=load_analysis_config(),
            display_tz=load_report_config()["daily"]["display_timezone"], paths=paths, send_orders=send_orders,
        ))
    return ctxs, mt5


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
    p.add_argument("--strategy", nargs="+", default=exec_run["strategies"], help="同時に動かす strategy（先頭ほど優先）")
    p.add_argument("--symbol", default=exec_run["symbol"])
    p.add_argument("--send-orders", action="store_true", help="実際に注文を出す（省略時は dry-run）")
    p.add_argument("--smoke-test", action="store_true", help="demo 口座で最小限の建玉→即決済を 1 回行い、注文経路を確認して終了")
    p.add_argument("--once", action="store_true", help="1 ステップだけ実行して終了")
    args = p.parse_args(argv)

    try:
        # smoke-test は戦略の backtest ゲートの対象外（戦略の注文ではない）。mode/demo の確認は build_contexts で行う
        ctxs, mt5 = build_contexts(args.strategy, args.symbol, args.send_orders and not args.smoke_test)
    except ExecutionBlocked as e:
        print(f"[BLOCKED] {e}")
        return 2
    except RuntimeError as e:  # MT5 未起動・未ログインなど
        print(f"[ERROR] {e}")
        return 3

    if args.smoke_test:
        try:
            return run_smoke(ctxs[0], datetime.now(timezone.utc))
        finally:
            mt5.shutdown()

    paths, poll_seconds = ctxs[0].paths, ctxs[0].exec_cfg["run"]["poll_seconds"]
    log_event(paths.event_log, "bot_started", strategies=args.strategy, symbol=args.symbol, send_orders=args.send_orders)
    print(f"[START] {', '.join(args.strategy)} {args.symbol} {'注文あり(demo)' if args.send_orders else 'dry-run'}")
    try:
        while True:
            try:
                run_step(ctxs, datetime.now(timezone.utc))
            except Exception as e:  # 1 回の失敗で止めない。ログに残して次の poll で再試行
                log_event(paths.event_log, "step_error", error=f"{type(e).__name__}: {e}")
                print(f"[ERROR] {type(e).__name__}: {e}")
                reconnect_if_lost(mt5, paths.event_log)
            if args.once:
                break
            time.sleep(poll_seconds)
    except KeyboardInterrupt:
        print("[STOP] 中断")
    finally:
        mt5.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
