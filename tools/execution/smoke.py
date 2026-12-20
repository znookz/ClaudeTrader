"""--smoke-test: demo 口座で 1 回だけ建てて即決済し、注文経路が実際に通ることを確認する。
strategy・trades.csv・risk_state は触らない（記録は bot_log.jsonl のみ）。lot は risk manager の決定をそのまま使う。"""
import time
from datetime import datetime, timedelta

from tools.news.event_calendar import assess_event_risk, load_events
from tools.risk.manager import TradeRequest, evaluate, load_state

from .journal import log_event
from .safety import is_halted

SIDE_LONG = 1
EXIT_OK = 0
EXIT_BLOCKED = 2
EXIT_FAILED = 4
SECONDS_PER_DAY = 86400


def run_smoke(ctx, now: datetime, sleep=time.sleep) -> int:
    cfg, run = ctx.exec_cfg["smoke"], ctx.exec_cfg["run"]
    paths, broker, symbol = ctx.paths, ctx.broker, ctx.symbol
    log = lambda name, **d: log_event(paths.event_log, name, **d)

    def blocked(reason: str, **d) -> int:
        log("smoke_blocked", reason=reason, **d)
        print(f"[SMOKE BLOCKED] {reason}")
        return EXIT_BLOCKED

    if is_halted(paths.halt_file):
        return blocked("halt file exists")
    if broker.open_positions(symbol, cfg["magic"]):
        return blocked("a smoke-test position is already open (magic %s); close it first" % cfg["magic"])

    events = load_events(paths.events_json)
    if events is None and run["require_event_calendar"]:
        return blocked("event calendar missing")
    event_risk = assess_event_risk(events, now, ctx.events_cfg)["event_risk"] if events is not None else "clear"

    tf, hours = ctx.params["timeframes"], ctx.params["timeframe_hours"]
    h4 = broker.get_bars(symbol, tf["signal"], hours[tf["signal"]], now - timedelta(days=ctx.exec_cfg["run"]["history_days_signal"]))
    median_spread = float(h4["spread"].tail(ctx.risk_cfg["spread"]["lookback_bars"]).median())

    info, quote = broker.symbol_info(symbol), broker.quote(symbol)
    risk_state = load_state(paths.risk_state, ctx.risk_cfg)
    risk_state.equity = broker.equity()  # 保存しない: smoke は risk 状態を変えない
    stop_distance = float(cfg["stop_distance"])
    request = TradeRequest(
        symbol=symbol, side=SIDE_LONG, price=quote.ask, stop_distance=stop_distance, spread_points=quote.spread_points,
        median_spread_points=median_spread, event_risk=event_risk, volatility_regime="normal",
    )
    decision = evaluate(request, risk_state, info, ctx.risk_cfg)
    log("smoke_risk", approved=decision.approved, lots=decision.lots, rejections=decision.rejections)
    if not decision.approved:
        return blocked("risk manager rejected", rejections=decision.rejections)

    comment = f"{ctx.exec_cfg['orders']['comment_prefix']}:smoke"
    deviation = ctx.exec_cfg["orders"]["max_deviation_points"]
    opened = broker.market_order(symbol, SIDE_LONG, decision.lots, quote.ask - stop_distance, comment, cfg["magic"], deviation)
    log("smoke_order_sent", ok=opened.ok, message=opened.message, lots=decision.lots, fill_price=opened.fill_price)
    print(f"[SMOKE] open  ok={opened.ok} lots={decision.lots} {opened.message}")
    if not opened.ok:
        return EXIT_FAILED

    sleep(cfg["hold_seconds"])
    for attempt in range(1, cfg["close_attempts"] + 1):
        positions = broker.open_positions(symbol, cfg["magic"])
        if not positions:
            break
        closed = broker.close_position(positions[0], deviation)
        log("smoke_close_sent", attempt=attempt, ok=closed.ok, message=closed.message)
        print(f"[SMOKE] close attempt {attempt} ok={closed.ok} {closed.message}")
        sleep(1)
    left = broker.open_positions(symbol, cfg["magic"])
    if left:
        log("smoke_close_failed", position_id=left[0].id)
        print(f"[SMOKE WARNING] position {left[0].id} is STILL OPEN (magic {cfg['magic']}); it has a server-side stop. Close it in MT5.")
        return EXIT_FAILED

    summary = broker.closed_deal_summary(opened.position_id) if opened.position_id else None
    if summary:
        cost = summary.profit + summary.swap + summary.commission
        log("smoke_done", position_id=opened.position_id, net=round(cost, 2), entry=summary.entry_price, exit=summary.exit_price)
        print(f"[SMOKE] done: entry {summary.entry_price} exit {summary.exit_price} net {cost:.2f}")
    else:
        log("smoke_done", position_id=opened.position_id, net=None)
        print("[SMOKE] done (deal history not available yet)")
    return EXIT_OK
