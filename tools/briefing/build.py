"""全ポジションの出力を 1 つの briefing（trade plan）にまとめる。
plan.action: NO_SIGNAL / BLOCKED（理由つき）/ CANDIDATE（ユーザー承認待ち）。
この関数は注文を出さない。"""
from datetime import datetime, timedelta

import pandas as pd

from tools.analysis.report import analyze
from tools.news.event_calendar import assess_event_risk
from tools.risk.manager import AccountState, TradeRequest, evaluate
from tools.strategy.base import validate_signals

ACTION_NO_SIGNAL = "NO_SIGNAL"
ACTION_BLOCKED = "BLOCKED"
ACTION_CANDIDATE = "CANDIDATE"
ACTION_MONITOR = "MONITOR"  # 承認済みの戦略がない間の『見るだけ』モード
STATUS_NONE = "NONE"
STATUS_PASS = "CRITERIA_MET"
SIDE_LABEL = {1: "ซื้อ (Long)", -1: "ขาย (Short)"}
MACRO_BULLISH = "bullish"
MACRO_BEARISH = "bearish"


def _signal_side(row) -> int:
    return 1 if row["enter_long"] else -1 if row["enter_short"] else 0


def build_briefing(
    *, symbol: str, strategy: str, params: dict, module, d1: pd.DataFrame, h4: pd.DataFrame,
    symbol_info: dict, events, macro: dict | None, macro_error: str | None, strategy_status: str,
    risk_state: AccountState, risk_cfg: dict, analysis_cfg: dict, events_cfg: dict,
    stale_data_hours: float, now: datetime, technical_frames: tuple[pd.DataFrame, pd.DataFrame] | None = None,
) -> dict:
    """d1 / h4 は strategy のシグナル用フレーム（day trading では H1 / M15）。technical の概況は
    analysis.toml の方向 / シグナル TF（D1 / H4）で作る必要があるので technical_frames で別に渡す。"""
    hours = params["timeframe_hours"][params["timeframes"]["signal"]]
    last_bar = h4["time"].iloc[-1]
    age_hours = (now - (last_bar + pd.Timedelta(hours=hours)).to_pydatetime()) / timedelta(hours=1)
    stale = age_hours > stale_data_hours

    tech_direction, tech_signal = technical_frames or (d1, h4)
    technical = analyze(symbol, tech_direction, tech_signal, analysis_cfg)
    event = assess_event_risk(events, now, events_cfg) if events is not None else None

    if module is None:  # 監視モード: 戦略なし。シグナルは出さず、相場の状況だけを出す
        row, side = None, 0
    else:
        signals = module.generate_signals(d1, h4, params)
        contract_errors = validate_signals(signals, h4)
        if contract_errors:
            raise ValueError(f"signal が contract に違反: {contract_errors}")
        row = signals.iloc[-1]
        side = _signal_side(row)

    blockers: list[str] = []
    warnings: list[str] = []
    risk = None
    if side:
        price = float(h4["close"].iloc[-1])
        median_spread = float(h4["spread"].tail(risk_cfg["spread"]["lookback_bars"]).median())
        request = TradeRequest(
            symbol=symbol, side=side, price=price, stop_distance=float(row["stop_distance"]),
            spread_points=float(h4["spread"].iloc[-1]), median_spread_points=median_spread,
            event_risk=event["event_risk"] if event else "clear",
            volatility_regime=technical["volatility"]["regime"],
        )
        risk = evaluate(request, risk_state, symbol_info, risk_cfg)
        if stale:
            blockers.append(f"ข้อมูลเก่า {age_hours:.0f} ชม. (เกิน {stale_data_hours:g} ชม.) ต้องดึงข้อมูลใหม่ก่อน")
        if strategy_status != STATUS_PASS:
            blockers.append(f"กลยุทธ์ยังไม่ผ่าน backtest (สถานะ: {strategy_status})")
        if event is None:
            blockers.append("ไม่มีข้อมูลปฏิทินข่าว (data/events/events.json) ไม่ทราบความเสี่ยงข่าว")
        blockers += risk.rejections
        warnings += risk.warnings
        if macro and ((side == -1 and macro["macro_bias"] == MACRO_BULLISH) or (side == 1 and macro["macro_bias"] == MACRO_BEARISH)):
            warnings.append(f"สวนทาง macro bias ({macro['macro_bias']}, คะแนน {macro['score']})")
    if event and event.get("coverage_gaps"):
        warnings.append(f"ปฏิทินข่าวล่วงหน้าไม่ครอบคลุม: {', '.join(event['coverage_gaps'])} (ไม่ทราบวันประกาศถัดไป ตรวจสอบเอง)")
    if macro is None:
        warnings.append(f"ไม่มีข้อมูล macro: {macro_error}")
    if stale and not side:
        warnings.append(f"ข้อมูลเก่า {age_hours:.0f} ชม.")

    action = ACTION_MONITOR if module is None else ACTION_NO_SIGNAL if not side else ACTION_BLOCKED if blockers else ACTION_CANDIDATE
    plan = {"action": action, "blockers": blockers, "warnings": warnings}
    if side:
        plan.update(
            side=side, entry_reason=row["entry_reason"], stop_distance=float(row["stop_distance"]),
            lots=risk.lots, risk_money=risk.risk_money, risk_pct=risk.risk_pct,
        )

    return {
        "generated_at_utc": now.isoformat(), "symbol": symbol, "strategy": strategy,
        "data": {"last_h4_bar_utc": last_bar.isoformat(), "age_hours": round(age_hours, 1), "stale": stale},
        "event_risk": event, "macro": macro, "macro_error": macro_error, "technical": technical,
        "strategy_status": strategy_status,
        "signal": {
            "side": side, "exit_long": False if row is None else bool(row["exit_long"]),
            "exit_short": False if row is None else bool(row["exit_short"]),
            "stop_distance": None if not side else float(row["stop_distance"]),
        },
        "account": {"equity": risk_state.equity, "consecutive_losses": risk_state.consecutive_losses, "open_positions": risk_state.open_positions},
        "plan": plan,
    }


def render_markdown(b: dict) -> str:
    """ユーザー向け（タイ語）の briefing。"""
    plan, tech = b["plan"], b["technical"]
    action_text = {
        ACTION_MONITOR: "โหมดเฝ้าตลาด: ยังไม่มีกลยุทธ์ที่ผ่านเกณฑ์ → **ไม่เทรด** (ข้อมูลด้านล่างไว้ติดตามสถานการณ์เท่านั้น)",
        ACTION_NO_SIGNAL: "ไม่มีสัญญาณเข้า → ไม่เทรด",
        ACTION_BLOCKED: "มีสัญญาณแต่ **ไม่เทรด** (ติดเงื่อนไขด้านล่าง)",
        ACTION_CANDIDATE: "**มีไม้ที่ผ่านทุกด่าน รออนุมัติจากคุณ**",
    }[plan["action"]]

    lines = [f"# Briefing {b['symbol']} ({b['strategy'] or 'โหมดเฝ้าตลาด'})", f"สร้างเมื่อ {b['generated_at_utc']} UTC", "", f"## สรุป: {action_text}", ""]
    if plan["action"] in (ACTION_BLOCKED, ACTION_CANDIDATE):
        lines += [
            f"- ทิศ: {SIDE_LABEL[plan['side']]} | stop ห่าง {plan['stop_distance']:.3f} | ขนาดที่ risk-manager คำนวณ: {plan['lots']:g} lot "
            f"(เสี่ยง ${plan['risk_money']:.2f} = {plan['risk_pct']:.2f}% ของทุน)",
            f"- เหตุผลที่เข้า: {plan['entry_reason']}",
        ]
    for blocker in plan["blockers"]:
        lines.append(f"- 🚫 {blocker}")
    for warning in plan["warnings"]:
        lines.append(f"- ⚠️ {warning}")

    ev, macro = b["event_risk"], b["macro"]
    lines += ["", "## ข่าวและ macro"]
    if ev:
        lines.append(f"- ความเสี่ยงข่าว: **{ev['event_risk']}**")
        for e in ev["upcoming"][:4]:
            lines.append(f"  - ข่าวถัดไป: {e['name']} {e['time_utc']} ({e['impact']})")
    else:
        lines.append("- ความเสี่ยงข่าว: ไม่ทราบ (ไม่มีปฏิทินข่าว)")
    lines.append(f"- macro bias ของทอง: **{macro['macro_bias']}** (คะแนน {macro['score']})" if macro else f"- macro bias: ไม่มีข้อมูล ({b['macro_error']})")

    d, s, v = tech["direction"], tech["signal"], tech["volatility"]
    lines += [
        "", "## Technical",
        f"- {d['timeframe']}: {d['trend']} (ADX {d['adx']}) | {s['timeframe']}: {s['trend']} (ADX {s['adx']}) | alignment: {tech['alignment']}",
        f"- ความผันผวน: {v['regime']} (ATR {d['timeframe']} {v['atr_direction']:.2f}, เปอร์เซ็นไทล์ {v['atr_percentile']})",
    ]
    near_s, near_r = tech["levels"]["support"][:2], tech["levels"]["resistance"][:2]
    lines.append("- แนวรับใกล้สุด: " + ", ".join(f"{l['price']:.2f} ({l['kind']})" for l in near_s))
    lines.append("- แนวต้านใกล้สุด: " + ", ".join(f"{l['price']:.2f} ({l['kind']})" for l in near_r))

    acct = b["account"]
    lines += [
        "", "## กลยุทธ์และบัญชี",
        (f"- สถานะ backtest ของ {b['strategy']}: **{b['strategy_status']}**" if b["strategy"] else
         "- ไม่มีกลยุทธ์ที่ใช้งาน (11 รูปแบบที่ทดสอบไม่ผ่านเกณฑ์ ดู llm-docs/lessons.md)"),
        f"- ข้อมูลล่าสุด: แท่ง H4 {b['data']['last_h4_bar_utc']} (เก่า {b['data']['age_hours']} ชม.)",
        f"- บัญชี (จากไฟล์สถานะ ไม่ใช่เรียลไทม์): equity {acct['equity']:.2f} | แพ้ติดกัน {acct['consecutive_losses']} | ไม้เปิดอยู่ {acct['open_positions']}",
        "", "> briefing นี้ไม่ส่ง order การเข้าไม้ทำผ่าน bot เท่านั้น และต้องได้รับอนุมัติจากคุณ",
    ]
    return "\n".join(lines)
