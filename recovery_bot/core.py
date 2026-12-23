"""กติกาที่ใช้ร่วมกันระหว่าง backtest, dry-run และ demo (ไม่แตะ MT5)"""
from dataclasses import dataclass

LONG, SHORT = 1, -1


@dataclass
class Plan:
    """แผนของชุดไม้หนึ่งชุด กำหนดตอนเปิดไม้แรกและไม่เปลี่ยนจนปิดชุด"""
    side: int
    lots: list
    step: float
    target_usd: float


def load_rules(cfg: dict, name: str) -> dict:
    return {**cfg["rules"], **cfg["variants"][name]}


def make_plan(rules: dict, side: int, deficit: float) -> Plan:
    scale, target = 1, rules["daily_goal_usd"]
    if deficit > 0 and "recovery_scale" in rules:
        scale = rules["recovery_scale"]
        target += min(deficit, rules["recovery_chunk_usd"])
    return Plan(side, [round(x * scale, 2) for x in rules["lots"]], rules["step_usd"], target)


def stop_price(plan: Plan, first_price: float) -> float:
    return first_price - plan.side * plan.step * len(plan.lots)


def add_price(plan: Plan, first_price: float, levels: int) -> float | None:
    """ราคาเข้า (ask สำหรับ Buy, bid สำหรับ Sell) ที่ต้องเพิ่มไม้ถัดไป · None = ครบชั้นแล้ว"""
    if levels >= len(plan.lots):
        return None
    return first_price - plan.side * plan.step * levels


def direction(h1_closes: list, period: int) -> int:
    """เทียบราคาปิด H1 ล่าสุดกับ EMA · ข้อมูลไม่พอ = 0"""
    if len(h1_closes) < period:
        return 0
    k, ema = 2 / (period + 1), h1_closes[0]
    for c in h1_closes[1:]:
        ema += k * (c - ema)
    last = h1_closes[-1]
    return LONG if last > ema else SHORT if last < ema else 0


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def can_open(rules: dict, weekday: int, minute: int, spread: float, today_pnl: float) -> bool:
    return (weekday < 5 and minutes(rules["session_start_utc"]) <= minute < minutes(rules["session_end_utc"])
            and spread <= rules["max_spread"] and today_pnl < rules["daily_goal_usd"])


def next_deficit(deficit: float, basket_pnl: float) -> float:
    return max(0.0, deficit - basket_pnl)
