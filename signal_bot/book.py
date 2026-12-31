"""กติกาก่อนเข้า, ไฟล์บันทึกผล, ทดลองย้อนหลัง และสรุปผล"""
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from lab_bot.book import minutes, utc_minute

from .engine import LONG, Bar, Signal, opposite_ok, same_side_ok
from .exits import at_risk, protection, stage_at

DAY = 86400
COLUMNS = ["signal_utc", "open_utc", "number", "side", "leg", "entry", "sl", "tp", "close_utc", "exit", "reason", "pnl_usd"]


@dataclass
class Leg:
    signal_t: int
    open_t: float
    side: int
    leg: str  # TP1 / TP2 / TP3
    entry: float
    sl: float
    tp: float
    number: int = 1
    position_id: int = 0
    stage: int = 0  # ขั้นของกฎใน exits.py
    why: str = ""  # เหตุผลที่บอทปิดเองตามกฎนั้น


def free_number(cfg: dict, legs: list[Leg]) -> int:
    """เลขน้อยที่สุดที่ไม่มีไม้ถืออยู่ (เต็มแล้ว = เลขสุดท้าย ซึ่ง entry_block จะไม่ให้เข้า)"""
    used, top = {x.number for x in legs}, cfg["signal"]["max_open"]
    return next((n for n in range(1, top + 1) if n not in used), top)


def target_of(cfg: dict, sig: Signal) -> tuple[str, float]:
    """(ชื่อ, ราคา) ของเป้าที่ไม้เดียวของสัญญาณใช้"""
    n = cfg["orders"]["target"]
    return f"TP{n}", sig.targets[n - 1]


def signal_price(cfg: dict, leg: Leg) -> float:
    """ราคาของสัญญาณ (เส้นเข้าบนกราฟ) ไม่ใช่ราคาที่ได้จริง · leg.sl คือ SL แรกเสมอ"""
    return leg.sl + leg.side * cfg["orders"]["sl"]


def entry_block(cfg: dict, now: float, sig: Signal, bid: float, ask: float, held: list[float],
                sides: list[tuple[int, float]], day_start: float, day_pnl: float, contract: float,
                waiting: list[int] = ()) -> str:
    """เหตุผลที่ห้ามเข้า ("" = เข้าได้) · held = ระยะที่ยังขาดทุนได้ของไม้ที่บอทถืออยู่ (exits.at_risk)
    sides = (ฝั่ง, ราคาของสัญญาณ) ของไม้เดียวกันนั้น · waiting = ฝั่งของไม้ที่ยังไม่ถึง TP2"""
    r, o = cfg["risk"], cfg["orders"]
    if utc_minute(now) > minutes(r["last_entry_utc"]):
        return "session"
    if ask - bid > r["max_spread"]:
        return "spread"
    if len(held) >= cfg["signal"]["max_open"]:
        return "max_open"
    if not opposite_ok(cfg["signal"], o, sig.side, sig.entry, sides):  # ราคาของสัญญาณ = ตัดสินเหมือนกราฟเสมอ
        return "opposite"
    if not same_side_ok(cfg["signal"], sig.side, waiting):
        return "same_side"
    price = ask if sig.side == LONG else bid
    if abs(price - sig.entry) > o["max_entry_gap"]:
        return "price_moved"
    distance = sum(held) + abs(price - sig.sl)  # ไม้ที่ไม่มี SL = ไม่จำกัด ให้บล็อกไม้ใหม่
    if max(-day_pnl, 0.0) + distance * o["lot"] * contract > day_start * r["daily_loss_limit_pct"] / 100:
        return "daily_loss_limit"
    return ""


def append_leg(path: Path, leg: Leg, close_t: float, price: float, reason: str, pnl: float) -> None:
    def stamp(t):
        return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLUMNS)
        w.writerow([stamp(leg.signal_t), stamp(leg.open_t), leg.number, "BUY" if leg.side == LONG else "SELL", leg.leg,
                    round(leg.entry, 3), round(leg.sl, 3), round(leg.tp, 3), stamp(close_t), round(price, 3), reason,
                    round(pnl, 2)])


def replay(bars: list[Bar], sigs: list[Signal], cfg: dict, balance: float, contract: float,
           worst_case: bool = False) -> tuple[list[tuple], dict]:
    """จำลองบอทบนแท่งย้อนหลัง: Spread ของแท่ง + slippage, SL ก่อน TP, ปิดหมดตอน flat
    แท่งที่เพิ่งถึง TP2 หรือใกล้ TP3 บอกไม่ได้ว่าย่อก่อนหรือหลัง: ปกติดูราคาปิดของแท่ง, worst_case = ย่อทีหลังเสมอ
    คืน ([(leg, close_t, price, reason, pnl)], {เหตุผลที่ไม่เข้า: จำนวน})"""
    r, slip = cfg["risk"], cfg["replay"]["slippage"]
    units = cfg["orders"]["lot"] * contract
    by_open = {s.opened: s for s in sigs}
    legs: list[Leg] = []
    done: list[tuple] = []
    blocked: dict[str, int] = {}
    day, day_start, halted = None, balance, False

    def close(leg: Leg, t: int, price: float, reason: str) -> None:
        nonlocal balance
        pnl = (price - leg.entry) * leg.side * units
        balance += pnl
        legs.remove(leg)
        done.append((leg, t, price, reason, pnl))

    def market(leg: Leg, bar: Bar, price: float) -> float:
        return price - slip if leg.side == LONG else price + bar.spread + slip

    for bar in bars[:-1]:
        if bar.t // DAY != day:
            for leg in list(legs):  # ข้อมูลขาดช่วง flat: ปิดที่ราคาเปิดของวันใหม่
                close(leg, bar.t, market(leg, bar, bar.open), "flat")
            day, day_start, halted = bar.t // DAY, balance, False
        flat = utc_minute(bar.t) >= minutes(r["flat_utc"])
        if flat:
            for leg in list(legs):
                close(leg, bar.t, market(leg, bar, bar.open), "flat")
        sig = by_open.get(bar.t)
        if sig:
            held = [at_risk(x.side, x.entry, protection(cfg, x)[0]) for x in legs]
            sides = [(x.side, signal_price(cfg, x)) for x in legs]
            why = "halted" if halted else entry_block(cfg, bar.t, sig, bar.open, bar.open + bar.spread, held, sides,
                                                      day_start, balance - day_start, contract,
                                                      [x.side for x in legs if x.stage < 1])
            if why:
                blocked[why] = blocked.get(why, 0) + 1
            else:
                entry = bar.open + bar.spread + slip if sig.side == LONG else bar.open - slip
                name, tp = target_of(cfg, sig)
                legs.append(Leg(sig.signal_t, bar.t, sig.side, name, entry, sig.sl, tp, free_number(cfg, legs)))
        for leg in list(legs):
            cost = 0.0 if leg.side == LONG else bar.spread
            worst, best = (bar.low, bar.high) if leg.side == LONG else (bar.high + cost, bar.low + cost)
            stop, back = protection(cfg, leg)
            out = stop if back is None else back
            if leg.side * (worst - out) <= 0:
                gap = min if leg.side == LONG else max  # เปิดแท่งเลยจุดออกไปแล้ว = ได้ราคาเปิด
                close(leg, bar.t, gap(bar.open + cost, out) - leg.side * slip, "sl" if back is None else f"back_tp{leg.stage}")
            elif leg.side * (best - leg.tp) >= 0:
                close(leg, bar.t, leg.tp, "tp")
            elif stage_at(cfg, leg, best) > leg.stage:
                leg.stage = stage_at(cfg, leg, best)
                back = protection(cfg, leg)[1]
                if leg.side * ((worst if worst_case else bar.close + cost) - back) <= 0:
                    close(leg, bar.t, back - leg.side * slip, f"back_tp{leg.stage}")
        floating = sum((bar.close + (bar.spread if x.side != LONG else 0.0) - x.entry) * x.side * units for x in legs)
        if not halted and day_start - balance - floating >= day_start * r["daily_loss_limit_pct"] / 100:
            halted = True
            for leg in list(legs):
                close(leg, bar.t, market(leg, bar, bar.close), "daily_limit")
    return done, blocked


def _line(name: str, values: list[float]) -> str:
    n = len(values)
    mean = sum(values) / n
    se = (sum((v - mean) ** 2 for v in values) / (n - 1) / n) ** 0.5 if n > 1 else 0.0
    return (f"  {name:<12} {n:>5}  ชนะ {sum(v > 0 for v in values) / n:>4.0%}  เฉลี่ย {mean:+7.2f} ±{se:.2f} USD"
            f"  รวม {sum(values):+9.2f} USD")


def summarize(path: Path) -> str:
    rows = []
    if path.exists():
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    if not rows:
        return f"ยังไม่มีไม้ที่ปิดแล้ว ({path})"

    def total(key) -> dict[str, float]:
        out: dict[str, float] = {}
        for x in rows:
            out[key(x)] = out.get(key(x), 0.0) + float(x["pnl_usd"])
        return out

    per_day = total(lambda x: x["open_utc"][:10])
    out = [f"{rows[0]['open_utc'][:10]} ถึง {rows[-1]['open_utc'][:10]} · {len(per_day)} วันที่มีไม้", "",
           _line("ต่อสัญญาณ", list(total(lambda x: x["signal_utc"]).values())), _line("ต่อวัน", list(per_day.values())),
           _line("ต่อเดือน", list(total(lambda x: x["open_utc"][:7]).values())), ""]
    for key in ("leg", "side", "reason"):
        for name in sorted({x[key] for x in rows}):
            out.append(_line(name, [float(x["pnl_usd"]) for x in rows if x[key] == name]))
        out.append("")
    return "\n".join(out).rstrip()
