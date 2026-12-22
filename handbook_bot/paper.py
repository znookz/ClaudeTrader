"""จำลองการถือออเดอร์ด้วยแท่ง (ใช้ทั้ง backtest และ dry_run) ตามหัวข้อ 12.13 และข้อสมมติ A15

กราฟเป็น Bid: Buy เข้าที่ Ask ออกที่ Bid · Sell เข้าที่ Bid ออกที่ Ask"""
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .detectors import Bar
from .risk import DAY, ContractSpec, OrderPlan, Policy


@dataclass
class Position:
    plan: OrderPlan
    open_t: int
    fill: int
    deadline: int | None


@dataclass
class Trade:
    plan: OrderPlan
    open_t: int
    close_t: int
    fill: int
    exit: int
    reason: str  # SL / TP / P5
    gross: float
    commission: float
    swap: float
    spread_cost: float
    slip_cost: float

    @property
    def net(self) -> float:
        return self.gross - self.commission + self.swap

    @property
    def r(self) -> float:
        return self.net / self.plan.risk_money


@dataclass
class PaperBook:
    spec: ContractSpec
    policy: Policy
    slippage: int  # tick ต่อครั้งที่ใช้คำสั่งตลาด/SL
    commission_per_lot: float
    rollover_hour: int
    position: Position | None = None
    trades: list[Trade] = field(default_factory=list)

    def open(self, plan: OrderPlan, t: int) -> Position:
        """G1: Slippage เลื่อนเฉพาะราคาที่ได้จริง SL/TP คงเดิม"""
        self.position = Position(plan, t, plan.entry + plan.dir * self.slippage, self.policy.close_deadline(t))
        return self.position

    def on_bar(self, b: Bar, seconds: int) -> Trade | None:
        """ตรวจทางจบ P1 ในแท่ง b · SL กับ TP อยู่ในแท่งเดียวกัน = นับว่าโดน SL"""
        p = self.position
        if p is None:
            return None
        d, plan = p.plan.dir, p.plan
        off = b.spread if d < 0 else 0  # Sell ปิดที่ Ask
        open_px = b.o + off
        if p.deadline is not None and b.t >= p.deadline:
            return self._close(open_px - d * self.slippage, b.t, "P5", self.slippage, off)
        if d * (open_px - plan.sl) <= 0:  # กระโดดข้าม SL → ราคาเปิด
            return self._close(open_px - d * self.slippage, b.t, "SL", self.slippage, off)
        worst, best = (b.l, b.h) if d > 0 else (b.h + off, b.l + off)
        if d * (worst - plan.sl) <= 0:
            return self._close(plan.sl - d * self.slippage, b.t + seconds, "SL", self.slippage, off)
        if d * (best - plan.tp) >= 0:
            return self._close(plan.tp, b.t + seconds, "TP", 0, off)
        return None

    def _nights(self, a: int, b: int) -> int:
        """จำนวนคืนที่คิด swap (วันสามเท่านับ 3)"""
        n = 0
        t = (a // DAY) * DAY + self.rollover_hour * 3600
        while t <= b:
            if t > a and datetime.fromtimestamp(t, timezone.utc).weekday() < 5:
                n += 3 if datetime.fromtimestamp(t, timezone.utc).weekday() == self.spec.triple_weekday else 1
            t += DAY
        return n

    def _close(self, px: int, t: int, reason: str, slip: int, off: int) -> Trade:
        p = self.position
        plan, tv = p.plan, self.spec.tick_value
        gross = plan.dir * (px - p.fill) * tv * plan.lot
        rate = self.spec.swap_long if plan.dir > 0 else self.spec.swap_short
        spread = plan.spread if plan.dir > 0 else off
        tr = Trade(plan, p.open_t, t, p.fill, px, reason, gross, self.commission_per_lot * plan.lot,
                   rate * plan.lot * self._nights(p.open_t, t), spread * tv * plan.lot, (self.slippage + slip) * tv * plan.lot)
        self.position = None
        self.trades.append(tr)
        return tr
