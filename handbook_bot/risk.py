"""G2–G4, G8, สูตร Lot (A.4) และกฎหยุดของวัน (A.8) — pure code ใช้ร่วมกันทุกโหมด"""
from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal

from .config import Rules, parse_hhmm, to_ticks
from .engine import FAIL_G4, FAIL_G8, FAIL_OTHER, OPENED, Outcome, Signal

DAY = 86400


@dataclass(frozen=True)
class ContractSpec:
    """ค่าของสัญญาที่อ่านจากโบรกเกอร์ (A.3) ห้ามพิมพ์ค่าคงที่ลงในโค้ด"""
    tick_size: float
    tick_value: float
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level: float = 0.0  # ดอลลาร์ของราคา
    digits: int = 2
    swap_long: float = 0.0  # เงินต่อ 1 Lot ต่อคืน
    swap_short: float = 0.0
    triple_weekday: int = 2  # วันพุธ (จันทร์ = 0)


@dataclass(frozen=True)
class Quote:
    bid: int
    ask: int

    @property
    def spread(self) -> int:
        return self.ask - self.bid


@dataclass
class OrderPlan:
    setup: int
    dir: int
    entry: int
    sl: int
    tp: int
    lot: float
    risk_money: float
    rr: float
    spread: int
    t: int
    plan_id: str
    zone_kind: str
    key: str
    tp_from_h1: bool = False
    from_m5: bool = False


def lot_size(day_balance: float, risk_pct: float, risk_ticks: int, spec: ContractSpec) -> tuple[float, float]:
    """A.4 คืน (Lot ที่คำนวณได้, Lot หลังปัดลง) · Lot หลังปัด = 0 เมื่อต่ำกว่าขั้นต่ำ"""
    money = Decimal(str(day_balance)) * Decimal(str(risk_pct)) / 100
    raw = money / (risk_ticks * Decimal(str(spec.tick_value)))
    step = Decimal(str(spec.volume_step))
    lot = (raw / step).to_integral_value(ROUND_DOWN) * step
    lot = min(lot, Decimal(str(spec.volume_max)))
    return float(raw), float(lot) if lot >= Decimal(str(spec.volume_min)) else 0.0


@dataclass
class Ledger:
    """กฎหยุดของวัน: จำนวนออเดอร์นับตามวันที่เปิด · ขาดทุน/แพ้ติดกันนับตามวันที่ปิด (A.8, P5)"""
    balance: float
    day: int = -1
    day_start_balance: float = 0.0
    closed_pnl: float = 0.0
    opened: int = 0
    streak: int = 0
    last_loss_t: int | None = None

    def roll(self, t: int, balance: float | None = None) -> None:
        """ขึ้นวันใหม่ตามเที่ยงคืนเวลา Server 〔U3〕 Balance ไม่รวมกำไรขาดทุนลอยตัว"""
        if balance is not None:
            self.balance = balance
        if t // DAY != self.day:
            self.day, self.day_start_balance = t // DAY, self.balance
            self.closed_pnl, self.opened, self.streak = 0.0, 0, 0

    def on_open(self, t: int) -> None:
        self.roll(t)
        self.opened += 1

    def on_close(self, t: int, net: float) -> None:
        """net = ยอดสุทธิที่เข้า Balance 〔A16〕 ผล 0 ไม่นับแพ้"""
        self.roll(t)
        self.balance += net
        self.closed_pnl += net
        if net < 0:
            self.streak += 1
            self.last_loss_t = t
        else:
            self.streak = 0

    @property
    def day_loss(self) -> float:
        return max(0.0, -self.closed_pnl)

    def loss_limit_ok(self, open_risk: float, new_risk: float, limit_pct: float) -> bool:
        return self.day_loss + open_risk + new_risk <= self.day_start_balance * limit_pct / 100 + 1e-9

    def to_dict(self) -> dict:
        return asdict(self)


class News:
    """ช่วงงดเทรดรอบข่าว (P6: ใช้กับการเปิดออเดอร์ใหม่เท่านั้น)"""

    def __init__(self, events: list[tuple[int, str]], blackout_min: int, required_types: tuple[str, ...] = (), required: bool = True):
        self.events = sorted(events)
        self.blackout = blackout_min * 60
        self.required = required
        self.first: dict[str, int] = {}
        self.last: dict[str, int] = {}
        for t, name in self.events:
            self.first.setdefault(name, t)
            self.last[name] = t
        self.types = required_types

    def missing(self, t: int) -> list[str]:
        """〔A13〕 ชนิดข่าวที่ปฏิทินไม่ครอบคลุมวันของ t (ต้องรู้ครั้งก่อนหน้า และครั้งถัดไปหรือของวันนี้)"""
        return [n for n in self.types if n not in self.last or self.last[n] // DAY < t // DAY or self.first[n] > t]

    def blocking(self, t: int) -> str | None:
        for et, name in self.events:
            if abs(et - t) <= self.blackout:
                return name
        return None

    def upcoming(self, t: int, n: int = 3) -> list[tuple[int, str]]:
        return [e for e in self.events if e[0] >= t][:n]


@dataclass
class Policy:
    """ค่าของตัวกรองและความเสี่ยงจาก config ในหน่วยที่ใช้คำนวณ"""
    rules: Rules
    risk_pct: float
    daily_limit_pct: float
    max_orders_day: int
    max_loss_streak: int
    cool_s: int
    session_start: time
    session_end: time
    spread_max: float  # tick
    close_time: time | None  # P5 (ก); None = (ข)

    @classmethod
    def from_config(cls, cfg: dict, rules: Rules, tick_size: float) -> "Policy":
        k, f, p5 = cfg["risk"], cfg["filters"], cfg["p5"]
        return cls(
            rules, k["risk_pct"], k["daily_limit_pct"], k["max_orders_day"], k["max_loss_streak"], k["cool_min"] * 60,
            parse_hhmm(f["session_start"]), parse_hhmm(f["session_end"]),
            to_ticks(f["normal_spread"], tick_size) * f["spread_max_factor"],
            parse_hhmm(p5["close_time"]) if p5["mode"] == "close" else None,
        )

    def in_session(self, t: int) -> bool:
        now = datetime.fromtimestamp(t, timezone.utc).time()
        if self.close_time and now >= self.close_time:
            return False  # P5 (ก): ไม่เปิดออเดอร์ใหม่หลังเวลาปิดบังคับ
        a, b = self.session_start, self.session_end
        return a <= now < b if a < b else now >= a or now < b

    def close_deadline(self, opened_t: int) -> int | None:
        """เวลาปิดบังคับแรกหลังเปิดออเดอร์"""
        if self.close_time is None:
            return None
        d = datetime.fromtimestamp(opened_t, timezone.utc)
        end = datetime.combine(d.date(), self.close_time, timezone.utc)
        return int((end if end > d else end + timedelta(days=1)).timestamp())


def price_order(sig: Signal, q: Quote, pol: Policy, spec: ContractSpec, ledger: Ledger) -> tuple[OrderPlan | None, list[str]]:
    """G1–G4 คิดจาก Bid/Ask ณ ตอนส่งคำสั่ง ห้ามขยับ SL/TP เพื่อให้ผ่าน"""
    r, d = pol.rules, sig.dir
    entry = d * (q.ask if d > 0 else q.bid)  # มุมมองฝั่ง Buy
    sl = sig.sl_ref - r.buffer - (q.spread if d < 0 else 0)
    if r.tp_rr:  # TP เป็นเท่าของความเสี่ยง: ไม่ใช้ TP ของ Setup และไม่ตรวจ G3
        between, tp = [], entry + int((r.tp_rr * (entry - sl)).to_integral_value(ROUND_CEILING))
    else:
        between = [p for p in sig.obstacles if entry < p < sig.tp]
        tp = min(between, default=sig.tp)
    risk, reward = entry - sl, tp - entry
    if risk <= 0 or reward <= 0:
        return None, ["G4:Entry เลย SL หรือ TP แล้ว"]
    codes = []
    if Decimal(reward) < r.min_rr * risk:
        codes.append("G4:RR ต่ำกว่าเกณฑ์")
    raw, lot = lot_size(ledger.day_start_balance, pol.risk_pct, risk, spec)
    if lot == 0:
        codes.append("G4:Lot ต่ำกว่าขั้นต่ำ")
    if min(risk, reward) * spec.tick_size < spec.stops_level:
        codes.append("G4:ใกล้กว่า Stops Level")
    plan = OrderPlan(sig.setup, d, d * entry, d * sl, d * tp, lot, lot * risk * spec.tick_value, reward / risk, q.spread, sig.t,
                     sig.plan_id, sig.zone_kind, sig.key, bool(between), sig.from_m5)
    return plan, codes


def check_filters(t: int, q: Quote, pol: Policy, ledger: Ledger, news: News | None, new_risk: float) -> list[str]:
    """G8 ณ เวลาที่แท่งยืนยันปิด"""
    codes = []
    if news is not None:
        if news.required and news.missing(t):
            codes.append("G8:ปฏิทินข่าวไม่ครอบคลุมวันนี้ (A13)")
        if news.blocking(t):
            codes.append("G8:ช่วงงดเทรดรอบข่าว")
    if q.spread > pol.spread_max:
        codes.append("G8:Spread กว้าง")
    if not pol.in_session(t):
        codes.append("G8:นอกช่วงเวลา")
    if ledger.last_loss_t is not None and t < ledger.last_loss_t + pol.cool_s:
        codes.append("G8:ยังไม่พ้นเวลาพัก")
    if ledger.opened >= pol.max_orders_day:
        codes.append("G8:ครบจำนวนออเดอร์ของวัน")
    if ledger.streak >= pol.max_loss_streak:
        codes.append("G8:แพ้ติดกันครบ")
    if not ledger.loss_limit_ok(0.0, new_risk, pol.daily_limit_pct):
        codes.append("G8:ขีดจำกัดขาดทุนต่อวัน")
    return codes


@dataclass
class Decision:
    outcome: Outcome
    order: OrderPlan | None = None


def decide(sig: Signal, q: Quote | None, pol: Policy, spec: ContractSpec, ledger: Ledger, news: News | None) -> Decision:
    """G4 และ G8 ของ Setup ที่ถูกเลือก (OPENED = ผ่านทุกข้อ ให้ส่งออเดอร์ได้)"""
    if q is None:
        return Decision(Outcome(FAIL_OTHER, ["G1:ไม่มีราคาเปิดของแท่งถัดไปทันเวลา"]))
    ledger.roll(sig.t)
    plan, g4 = price_order(sig, q, pol, spec, ledger)
    g8 = check_filters(sig.t, q, pol, ledger, news, plan.risk_money if plan else 0.0)
    text = ""
    if plan:
        ts = spec.tick_size
        text = f"Entry {plan.entry * ts:.3f} SL {plan.sl * ts:.3f} TP {plan.tp * ts:.3f} RR {plan.rr:.2f} Lot {plan.lot}" + (" (G3: TP = Swing ของ H1)" if plan.tp_from_h1 else "")
    if g8 or g4:
        return Decision(Outcome(FAIL_G8 if g8 else FAIL_G4, g8 + g4, text), plan)
    return Decision(Outcome(OPENED, [], text), plan)
