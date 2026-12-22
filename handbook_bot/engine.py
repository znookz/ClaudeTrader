"""เครื่องกฎของตำราบทที่ 12: Setup B/S/K/T/V + G5–G7 + P3/P4 + ตารางทิศ 12.4

- pure code: ไม่รู้จัก MT5 ใช้ตัวเดียวกันทั้ง backtest, dry_run และ demo
- G4/G8 และการส่งออเดอร์อยู่ที่ `gate` (position_open / try_open)
- ฝั่ง Sell = ฝั่ง Buy บนแท่งกลับเครื่องหมาย (View dir=-1) ในคลาส View ทุกคำเป็นมุมมองฝั่ง Buy
- ลำดับต่อแท่ง (5.2): เงื่อนไขกราฟ → P3 → เลือก Setup (G7) → G4/G8"""
from collections import deque
from dataclasses import dataclass, field
from typing import Protocol

from .config import Rules
from .detectors import UP, Bar, Series, Swing, Zone, d5_sweep, d6_fvg, d7_confirm, mirror

M5, M15, H1, H4 = 300, 900, 3600, 14400
BREAKOUT, RETEST, REVERSAL = 3, 4, 5
GAP = 6  # ไม่ใช่กฎของตำรา: ราคากลับเข้า FVG ใด ๆ ของ M15 แล้วมีแท่งยืนยัน (ใช้ V5–V6 ของตำราเป็นแบบ)
BREAK = 7  # ไม่ใช่กฎของตำรา: ปิดทะลุยอดแรกหลัง Swing Low (จากรูปของผู้ใช้ 2026-12-22)
ZONE_ORDER = {"a": 0, "b": 1, "fvg": 2}  # B2/S2

OPENED, FAIL_G4, FAIL_G8, FAIL_OTHER = "OPENED", "G4", "G8", "OTHER"


@dataclass
class Signal:
    """Setup ที่เงื่อนไขกราฟครบถึงแท่งยืนยัน ราคาทุกตัวอยู่ในมุมมองของ dir (Sell = กลับเครื่องหมาย)"""
    setup: int
    dir: int
    t: int  # เวลาปิดของแท่งยืนยัน
    sl_ref: int
    tp: int
    obstacles: list[int]  # G3: Swing High ของ H1 ใน H1_LOOKBACK ที่ยังไม่เคยถูกปิดเลย
    zone_kind: str
    plan_id: str
    from_m5: bool = False
    notes: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.t}|{self.setup}|{self.plan_id}|{'M5' if self.from_m5 else 'M15'}"


@dataclass
class Outcome:
    status: str  # OPENED / G4 / G8 / OTHER
    codes: list[str] = field(default_factory=list)
    text: str = ""


class Gate(Protocol):
    def position_open(self) -> bool: ...
    def try_open(self, signal: Signal) -> Outcome: ...


@dataclass
class Event:
    t: int
    dir: int
    kind: str  # start / progress / cancel / used / opened / zone / info
    code: str
    plan: str
    text: str


@dataclass
class PullbackPlan:  # Setup 1/2
    zone: Zone
    start: int
    sweep: int | None = None
    m5_low: int | None = None

    @property
    def id(self) -> str:
        return self.zone.id


@dataclass
class RetestPlan:  # Setup 4
    level: int
    t1: int
    brk: int
    height: int
    id: str
    touch: int | None = None


@dataclass
class ReversalPlan:  # Setup 5
    zone: Zone
    sweep: int
    choch: int | None = None
    broken: Swing | None = None
    fvg: Zone | None = None
    ret: int | None = None

    @property
    def id(self) -> str:
        return self.zone.id


@dataclass
class GapPlan:  # Setup 6
    zone: Zone
    ret: int

    @property
    def id(self) -> str:
        return self.zone.id


@dataclass
class Candidate:
    signal: Signal
    plan: object
    order: int


class View:
    """โครงสร้าง โซน ระดับ และแผนของฝั่งเดียว"""

    def __init__(self, direction: int, rules: Rules, log):
        self.dir, self.r = direction, rules
        n = rules.swing_n
        self.h4, self.h1, self.m15, self.m5 = Series(n, H4), Series(n, H1), Series(n, M15), Series(n, M5)
        self.zones: dict[str, Zone] = {}
        self.used_zones: dict[str, str] = {}
        self.used_levels: list[tuple[int, int, str]] = []  # (ราคา, แท่งที่แผนจบ, เหตุ)
        self.pullbacks: list[PullbackPlan] = []
        self.retests: list[RetestPlan] = []
        self.reversals: list[ReversalPlan] = []
        self.gaps: list[GapPlan] = []
        self.h4_bos = 0
        self.brk = Series(rules.break_swing_n, M15)  # Swing ของ Setup 7 เท่านั้น
        self.h1_break = False  # ยกเลิก (ข): H1 ปิดต่ำกว่า Swing Low ล่าสุดของ H1
        self._log = log
        self.now = 0

    # ---------- ตัวช่วย ----------
    def letter(self, buy: str) -> str:
        """B1 → S1 เมื่อเป็นฝั่ง Sell (K/T/V ใช้รหัสเดียวกันทั้งสองฝั่ง)"""
        return buy.replace("B", "S", 1) if self.dir < 0 and buy.startswith("B") else buy

    def price(self, p: int) -> int:
        return self.dir * p

    def log(self, kind: str, code: str, plan: str, text: str) -> None:
        self._log(Event(self.now, self.dir, kind, self.letter(code), plan, text))

    @property
    def dir_trend(self) -> bool:
        return self.h4.trend() == UP and self.h1.trend() == UP

    @property
    def dir_reversal(self) -> bool:
        return self.h4.trend() == UP and self.h1.trend() != UP

    # ---------- โซน ----------
    def _set_zone(self, slot: str, z: Zone | None) -> None:
        cur = self.zones.get(slot)
        if z is None or (cur and cur.id == z.id):
            return
        if cur and cur.state == "fresh":
            cur.state = "retired"
            self.log("zone", "G7:โซนล่าสุดเปลี่ยน", cur.id, "ราคายังไม่เข้า เลิกใช้")
        if z.id in self.used_zones:
            z.state = "used"
        elif z.kind not in ("fvg", "gap") and (not self.m15.times or z.avail_t < self.m15.times[0]):
            z.state = "unverifiable"  # ไม่มี M15 ตั้งแต่โซนเริ่มใช้ได้ → ตรวจ B3/V2 ไม่ได้ = ไม่เข้า
        self.zones[slot] = z

    def use_zone(self, z: Zone, reason: str) -> None:
        z.state = "used"
        self.used_zones[z.id] = reason
        self.log("used", reason, z.id, "โซนถือว่าใช้แล้ว")

    def on_h4(self, b: Bar) -> None:
        self.h4.push(b)
        if self.h4.highs and b.c > self.h4.highs[-1].price:
            self.h4_bos = UP
        elif self.h4.lows and b.c < self.h4.lows[-1].price:
            self.h4_bos = -UP
        self._set_zone("H4a", self.h4.zone_a("H4"))
        self._set_zone("H4b", self.h4.zone_b("H4"))

    def on_h1(self, b: Bar) -> None:
        self.h1.push(b)
        self.h1_break |= self.h1.below_low[-1] >= 0
        self._set_zone("H1a", self.h1.zone_a("H1"))
        self._set_zone("H1b", self.h1.zone_b("H1"))

    def _entered(self, slots: tuple[str, ...], b: Bar) -> list[Zone]:
        zs = [self.zones[s] for s in slots if s in self.zones]
        return [z for z in zs if z.state == "fresh" and b.t >= z.avail_t and b.l <= z.hi]  # D8

    # ---------- ระดับ (G7) ----------
    def level_used(self, level: int, i: int) -> str | None:
        for p in self.retests:
            if abs(p.level - level) <= self.r.tol:
                return "แผน Retest ใช้อยู่"
        for lv, end, why in reversed(self.used_levels):
            if i - end <= self.r.level_lookback and abs(lv - level) <= self.r.tol:
                return why
        return None

    def use_level(self, level: int, i: int, reason: str) -> None:
        self.used_levels = [u for u in self.used_levels if i - u[1] <= self.r.level_lookback]
        self.used_levels.append((level, i, reason))
        self.log("used", reason, f"L:{self.price(level)}", "ระดับถือว่าใช้แล้ว")

    def level_group(self) -> tuple[int, int] | None:
        """K2/T2: (R, idx ของจุดแตะแรก) ประเมิน ณ แท่งปัจจุบัน"""
        i, highs = self.m15.i, self.m15.highs
        if not highs or i - highs[-1].idx > self.r.level_lookback:
            return None
        ref, members = highs[-1].price, []
        for s in reversed(highs):
            if i - s.idx > self.r.level_lookback:
                break
            if abs(s.price - ref) <= self.r.tol:
                members.append(s)
        if len(members) < 2:
            return None
        return max(s.price for s in members), members[-1].idx

    # ---------- สร้างสัญญาณ ----------
    def signal(self, setup: int, sl_ref: int, tp: int, kind: str, pid: str, t: int, m5: bool = False, **notes) -> Signal:
        hi1 = self.h1
        obstacles = []
        for s in reversed(hi1.highs):
            if hi1.i - s.idx > self.r.h1_lookback:
                break
            if s.broken_idx is None:
                obstacles.append(s.price)
        return Signal(setup, self.dir, t, sl_ref, tp, obstacles, kind, pid, m5, notes)

    def pullback_tp(self, p: PullbackPlan) -> int | None:
        """TP ของ B/S: High สูงสุดตั้งแต่โซนเริ่มใช้ได้ถึงแท่ง Sweep ต้องเป็น Swing High ที่ยืนยันแล้ว"""
        a = self.m15.index_from(p.zone.avail_t)
        top = max(x.h for x in self.m15.bars[a:p.sweep + 1])
        return top if self.m15.is_swing_high_at(top, a, p.sweep) else None

    # ---------- M15 ----------
    def on_m15(self, b: Bar) -> list[Candidate]:
        self.m15.push(b)
        self.now = b.t + M15
        out: list[Candidate] = []
        self._start_pullbacks(b)
        self.pullbacks = [p for p in self.pullbacks if self._step_pullback(p, b, out)]
        self.retests = [p for p in self.retests if self._step_retest(p, b, out)]
        self._levels(b, out)
        new_fvg = self.m15.d10_zone()
        self.reversals = [p for p in self.reversals if self._step_reversal(p, b, new_fvg, out)]
        self._start_reversal(b)
        if GAP in self.r.enabled_setups:
            self._gaps(b, out)
        if BREAK in self.r.enabled_setups:
            self._break(b, out)
        if new_fvg:  # โซนใหม่ใช้ได้ตั้งแต่แท่งถัดไป
            self._set_zone("FVG", new_fvg)
        self.h1_break = False
        return out

    def _start_pullbacks(self, b: Bar) -> None:
        entered = self._entered(("H1a", "H1b", "FVG"), b)
        if not entered:
            return
        if not self.dir_trend:
            for z in entered:
                self.use_zone(z, "12.4:ทิศไม่ตรง ณ แท่งที่แผนเริ่ม")
            return
        first, *rest = entered
        first.state = "active"
        self.used_zones[first.id] = "แผน"
        self.pullbacks.append(PullbackPlan(first, self.m15.i))
        self.log("start", "B3", first.id, f"ราคาเข้าโซน {first.kind} ครั้งแรก")
        for z in rest:
            self.use_zone(z, "B2:แท่งเดียวกันเข้าหลายโซน")

    def _cancel(self, code: str, pid: str, text: str) -> bool:
        self.log("cancel", code, pid, text)
        return False

    def _step_pullback(self, p: PullbackPlan, b: Bar, out: list[Candidate]) -> bool:
        i, z = self.m15.i, p.zone
        if b.c < z.lo:
            return self._cancel("B:ยกเลิก(ก)", p.id, "M15 ปิดเลยขอบไกลของโซน")
        if self.h1_break:
            return self._cancel("B:ยกเลิก(ข)", p.id, "H1 ปิดเลย Swing ล่าสุดของ H1")
        if p.sweep is not None and b.c < self.m15.bars[p.sweep].l:
            return self._cancel("B:ยกเลิก(ฉ)", p.id, "M15 ปิดเลยปลายไส้ของแท่ง Sweep")
        if p.sweep is not None and self.m15.first_up[i]:
            if d7_confirm(b, self.r.body_min):
                if not self.dir_trend:
                    return self._cancel("B:12.4", p.id, "ทิศ H4/H1 ไม่ตรงตาราง ณ แท่งยืนยัน")
                tp = b.c if self.r.tp_rr else self.pullback_tp(p)
                if tp is None:
                    return self._cancel("B:TP ไม่ใช่ Swing", p.id, "จุดสูงสุดก่อนย่อไม่ใช่ Swing ที่ยืนยันแล้ว")
                sig = self.signal(1 if self.dir > 0 else 2, self.m15.min_low(p.sweep, i), tp, z.kind, p.id, self.now,
                                  sweep_t=self.m15.times[p.sweep])
                out.append(Candidate(sig, p, ZONE_ORDER[z.kind]))
                return False
            self.log("progress", "G6:B5", p.id, "แท่งแรกที่ปิดเลย Swing ไม่ผ่าน D7 → รอ Swing ใหม่")
        if p.sweep is None and self.m15.lows and d5_sweep(b, self.m15.lows[-1].price) and b.l <= z.hi:
            p.sweep = i
            self.log("progress", "B4", p.id, "แท่ง Sweep แรกของแผน")
        if i - p.start >= self.r.max_wait:  # แท่งนี้คือแท่งสุดท้ายที่ใช้ได้ (G5)
            return self._cancel("B:ยกเลิก(ค)", p.id, "ไม่เกิด B5 ภายใน MAX_WAIT" if p.sweep is not None else "ไม่เกิด B4/B5 ภายใน MAX_WAIT")
        return True

    def _levels(self, b: Bar, out: list[Candidate]) -> None:
        """K2–K4 / T2–T3: แท่งแรกที่ปิดเหนือระดับนับจากจุดแตะแรก"""
        g = self.level_group()
        if g is None:
            return
        level, t1 = g
        m, i = self.m15, self.m15.i
        if max(x.c for x in m.bars[t1:i]) > level:
            return  # ถูกปิดเหนือไปก่อนแล้ว ไม่ใช่ "ครั้งแรก"
        frame_broken = any(m.below_low[k] > t1 for k in range(t1 + 1, i))
        if b.c <= level:
            if m.below_low[i] > t1 and self.level_used(level, i) is None:
                self.use_level(level, i, "K:ยกเลิก(ข) กรอบเสียทรง")
            return
        pid = f"L{self.price(level)}@{m.times[t1]}"
        why = self.level_used(level, i)
        if why:
            self.log("info", "G7:ระดับนี้ใช้ไปแล้ว", pid, why)
            return
        if not d7_confirm(b, self.r.body_min):
            return self.use_level(level, i, "G6:K4/T3 ไม่ผ่าน D7")
        if frame_broken:
            return self.use_level(level, i, "K:ยกเลิก(ข) กรอบเสียทรง")
        if not self.dir_trend:
            return self.use_level(level, i, "12.4:แท่งทะลุสวนทิศ H4/H1")
        retest = RetestPlan(level, t1, i, level - m.min_low(t1, i - 1), pid)
        if i - t1 < self.r.range_min or BREAKOUT not in self.r.enabled_setups:
            self.log("info", "K3", pid, f"กรอบยาว {i - t1} แท่ง → ระดับยังใช้กับ Retest ได้ 1 ครั้ง")
            self._start_retest(retest)
            return
        if not m.lows or m.lows[-1].idx <= t1:
            return self.use_level(level, i, "K:ไม่มี Swing สำหรับ SL")
        sig = self.signal(BREAKOUT, m.lows[-1].price, level + retest.height, "level", pid, self.now, level=self.price(level))
        out.append(Candidate(sig, retest, 0))

    def _start_retest(self, p: RetestPlan) -> None:
        if RETEST not in self.r.enabled_setups:
            return self.use_level(p.level, self.m15.i, "ปิด Setup 4")
        self.retests.append(p)
        self.log("start", "T3", p.id, "แท่งทะลุ เริ่มรอ Retest")

    def _step_retest(self, p: RetestPlan, b: Bar, out: list[Candidate]) -> bool:
        i, r, m = self.m15.i, self.r, self.m15
        lo, hi = p.level - r.tol, p.level + r.tol
        code = None
        if b.c < lo:
            code, text = "T:ยกเลิก(ก)", "M15 ปิดกลับเข้ากรอบ (Fakeout)"
        elif b.h >= p.level + p.height:
            code, text = "T:ยกเลิก(ง)", "ราคาถึงระดับ TP ก่อนเกิดแท่งปฏิเสธ"
        else:
            if p.touch is None and b.l <= hi:
                p.touch = i
                self.log("progress", "T4", p.id, "แตะโซน Retest ครั้งแรก")
            if p.touch is not None and b.l <= hi and b.c > p.level and b.c > m.bars[i - 1].h and d7_confirm(b, r.body_min):
                if self.dir_trend:
                    sig = self.signal(RETEST, m.min_low(p.touch, i), p.level + p.height, "level", p.id, self.now, level=self.price(p.level))
                    out.append(Candidate(sig, p, 0))
                    return False
                code, text = "T:12.4", "ทิศ H4/H1 ไม่ตรงตาราง ณ แท่งปฏิเสธ"
            elif p.touch is None and i - p.brk >= r.max_wait:
                code, text = "T:ยกเลิก(ข)", "ไม่กลับมาแตะโซนภายใน MAX_WAIT"
            elif p.touch is not None and i - p.touch >= r.max_wait:
                code, text = "T:ยกเลิก(ค)", "ไม่เกิดแท่งปฏิเสธภายใน MAX_WAIT"
        if code is None:
            return True
        self.used_levels.append((p.level, i, code))
        return self._cancel(code, p.id, text)

    def _start_reversal(self, b: Bar) -> None:
        for slot in ("H4a", "H4b"):  # V2: ตั้งแต่โซนใช้ได้ ห้ามมี M15 ปิดต่ำกว่าขอบล่าง
            z = self.zones.get(slot)
            if z and z.state == "fresh" and b.t >= z.avail_t and b.c < z.lo:
                self.use_zone(z, "V2:M15 ปิดเลยขอบไกลของโซน H4")
        if REVERSAL not in self.r.enabled_setups:
            return
        if not self.m15.lows or not d5_sweep(b, self.m15.lows[-1].price) or self.m15.trend() != -1:
            return
        zs = [z for z in self._entered(("H4a", "H4b"), b) if z.lo <= b.l]
        if not zs:
            return
        if not self.dir_reversal:
            for z in zs:
                if self.r.n17 == "zone":
                    self.use_zone(z, "N17:ทิศไม่ตรง ณ แท่ง Sweep ของ Reversal")
                else:
                    self.log("info", "N17:เลิกใช้เฉพาะแท่ง Sweep", z.id, "")
            return
        first, *rest = zs
        first.state = "active"
        self.used_zones[first.id] = "แผน"
        self.reversals.append(ReversalPlan(first, self.m15.i))
        self.log("start", "V3", first.id, "แท่ง Sweep ในโซน H4")
        for z in rest:
            self.use_zone(z, "V:แท่ง Sweep เดียวกันเข้าหลายโซน H4")

    @property
    def dir_gap(self) -> bool:
        """h4h1 = ตารางของตำรา · h4 = D2 ของ H4 · h4_bos = ฝั่งที่ H4 ปิดทะลุ Swing ล่าสุด (มีทิศเสมอ) · any = ไม่กรอง"""
        return {"h4h1": self.dir_trend, "h4": self.h4.trend() == UP, "h4_bos": self.h4_bos == UP, "any": True}[self.r.gap_direction]

    def _break(self, b: Bar, out: list[Candidate]) -> None:
        """Setup 7: Swing Low → Swing High หลังจากนั้น → แท่งแรกที่ปิดเหนือ High นั้นและผ่าน D7 · SL ใต้ Swing Low"""
        s = self.brk
        s.push(b)
        top = s.first_up[-1]
        if top is None or not s.lows or s.lows[-1].idx >= top.idx or not d7_confirm(b, self.r.body_min):
            return
        low = s.lows[-1]
        pid = f"BRK:{top.bar.t}"
        out.append(Candidate(self.signal(BREAK, s.min_low(low.idx, s.i), b.c, "break", pid, self.now), None, 0))

    def _gaps(self, b: Bar, out: list[Candidate]) -> None:
        """Setup 6: ติดตาม FVG ล่าสุดของฝั่งนี้ · ใช้ได้ครั้งเดียว · ตรวจทิศตอนเข้าโซนและตอนยืนยัน"""
        for z in self._entered(("GAP",), b):
            if self.dir_gap:
                z.state = "active"
                self.used_zones[z.id] = "แผน"
                self.gaps.append(GapPlan(z, self.m15.i))
                self.log("start", "F2", z.id, "ราคากลับเข้า FVG ครั้งแรก")
            else:
                self.use_zone(z, "F:ทิศไม่ตรง ณ แท่งที่เข้า FVG")
        self.gaps = [p for p in self.gaps if self._step_gap(p, b, out)]
        m = self.m15
        gap = d6_fvg(m.bars[-3], b) if len(m.bars) >= 3 else None
        if gap:  # ใช้ได้ตั้งแต่แท่งถัดไป
            self._set_zone("GAP", Zone("M15", "gap", m.bars[-2].t, gap[0], gap[1], b.t + M15))

    def _step_gap(self, p: GapPlan, b: Bar, out: list[Candidate]) -> bool:
        m, i, z = self.m15, self.m15.i, p.zone
        if b.c < z.lo:
            return self._cancel("F:ยกเลิก(ก)", p.id, "M15 ปิดเลยขอบไกลของ FVG")
        if b.l <= z.hi and b.c > m.bars[i - 1].h and d7_confirm(b, self.r.body_min):
            if not self.dir_gap:
                return self._cancel("F:ทิศ", p.id, "ทิศไม่ตรง ณ แท่งยืนยัน")
            out.append(Candidate(self.signal(GAP, m.min_low(p.ret, i), b.c, "gap", p.id, self.now), p, 0))
            return False
        if i - p.ret >= self.r.max_wait:
            return self._cancel("F:ยกเลิก(ข)", p.id, "ไม่เกิดแท่งยืนยันภายใน MAX_WAIT")
        return True

    def _step_reversal(self, p: ReversalPlan, b: Bar, new_fvg: Zone | None, out: list[Candidate]) -> bool:
        m, i, w = self.m15, self.m15.i, self.r.max_wait
        if b.c < p.zone.lo or b.c < m.bars[p.sweep].l:
            return self._cancel("V:ยกเลิก(ก)", p.id, "M15 ปิดเลยโซน H4 หรือปลายไส้ของแท่ง Sweep")
        if p.choch is None:
            if m.first_up[i]:
                p.choch, p.broken = i, m.first_up[i]
                self.log("progress", "V4", p.id, "CHoCH")
            elif i - p.sweep >= w:
                return self._cancel("V:ยกเลิก(ค)V4", p.id, "ไม่เกิด CHoCH ภายใน MAX_WAIT")
            return True
        if p.fvg is None:  # แท่งถัดจาก CHoCH = แท่งที่ 3
            if new_fvg is None:
                return self._cancel("V5:ไม่มี FVG", p.id, "แท่ง CHoCH ไม่ทิ้ง FVG")
            p.fvg = new_fvg
            self.used_zones[new_fvg.id] = "V5"  # โซนเดียวกันใช้ได้ครั้งเดียว
            return True
        lo, hi = p.fvg.lo, p.fvg.hi
        if b.c < lo:
            return self._cancel("V:ยกเลิก(ข)", p.id, "M15 ปิดเลย FVG ก่อนเกิดแท่งยืนยัน")
        if p.ret is None:
            if b.l <= hi:
                p.ret = i
                self.log("progress", "V5", p.id, "ราคากลับเข้า FVG")
            elif new_fvg:
                return self._cancel("V:ยกเลิก(ข)", p.id, "มี FVG ใหม่ทิศเดียวกันก่อนราคากลับเข้า")
            elif i - p.choch >= w:
                return self._cancel("V:ยกเลิก(ค)V5", p.id, "ราคาไม่กลับเข้า FVG ภายใน MAX_WAIT")
            else:
                return True
        if lo <= b.l <= hi and b.c > m.bars[i - 1].h and d7_confirm(b, self.r.body_min):
            if not self.dir_reversal:
                return self._cancel("V:12.4", p.id, "ทิศ H4/H1 ไม่ตรงตาราง ณ แท่งยืนยัน")
            before = [s for s in m.highs if s.idx < p.broken.idx][-1:] if p.broken else []
            if self.r.tp_rr:
                before = [Swing(i, b.c, b)]
            elif not before or before[0].price <= b.c:
                return self._cancel("V:ไม่มี TP", p.id, "ไม่มี Swing High ก่อนหน้า หรือไม่สูงกว่า Entry")
            sig = self.signal(REVERSAL, m.min_low(p.sweep, i), before[0].price, p.zone.kind, p.id, self.now)
            out.append(Candidate(sig, p, ZONE_ORDER[p.zone.kind]))
            return False
        if i - p.ret >= w:
            return self._cancel("V:ยกเลิก(ค)V6", p.id, "ไม่เกิดแท่งยืนยันภายใน MAX_WAIT")
        return True

    # ---------- โหมด M5 (12.10) ----------
    def on_m5(self, b: Bar) -> list[Candidate]:
        self.m5.push(b)
        self.now = b.t + M5
        out = []
        for p in list(self.pullbacks):
            if p.sweep is None or b.t < self.m15.close_time(p.sweep):
                continue  # เริ่มดู M5 หลังแท่ง Sweep ของ M15 ปิดแล้วเท่านั้น
            p.m5_low = b.l if p.m5_low is None else min(p.m5_low, b.l)
            if not self.m5.first_up[-1]:
                continue
            if not d7_confirm(b, self.r.body_min):
                self.log("progress", "G6:M5", p.id, "แท่ง M5 ที่ปิดเลย Swing ไม่ผ่าน D7")
                continue
            if not self.dir_trend:
                self.pullbacks.remove(p)
                self._cancel("B:12.4", p.id, "ทิศ H4/H1 ไม่ตรงตาราง ณ แท่งยืนยัน M5")
                continue
            tp = b.c if self.r.tp_rr else self.pullback_tp(p)
            if tp is None:  # ข้อยกเว้นของ 12.10 ข้อ 4 มีเฉพาะ RR/Lot (G4)
                self.pullbacks.remove(p)
                self._cancel("B:TP ไม่ใช่ Swing", p.id, "จุดสูงสุดก่อนย่อไม่ใช่ Swing ที่ยืนยันแล้ว")
                continue
            low = min(self.m15.min_low(p.sweep, self.m15.i), p.m5_low)
            sig = self.signal(1 if self.dir > 0 else 2, low, tp, p.zone.kind, p.id, self.now, True, sweep_t=self.m15.times[p.sweep])
            out.append(Candidate(sig, p, ZONE_ORDER[p.zone.kind]))
        return out

    # ---------- ผลของ Candidate ----------
    def finalize(self, c: Candidate, status: str, codes: list[str], text: str) -> None:
        p, s = c.plan, c.signal
        for code in codes or [status]:
            self.log("opened" if status == OPENED else "cancel", code, s.plan_id, text)
        if s.from_m5:
            if status != FAIL_G4 and p in self.pullbacks:  # 12.10 ข้อ 4: ไม่ผ่าน G4 → แผนยังอยู่
                self.pullbacks.remove(p)
            if status == FAIL_G4:
                return
        if s.setup in (1, 2, REVERSAL, GAP):
            p.zone.state = "used"
            self.used_zones[p.zone.id] = status
        elif s.setup == BREAK:
            return  # การปิดทะลุ "ครั้งแรก" เกิดได้ครั้งเดียวต่อ Swing
        elif s.setup == BREAKOUT and status in (FAIL_G4, FAIL_G8):
            self.log("info", f"G7:Breakout ไม่เปิด ({status})", s.plan_id, "ระดับยังใช้กับ Retest ได้ 1 ครั้ง")
            self._start_retest(p)
        else:
            self.use_level(p.level, self.m15.i, f"ระดับ:{status}")


class Engine:
    def __init__(self, rules: Rules, on_event=None):
        self.r = rules
        self.on_event = on_event or (lambda e: None)
        self.views = {d: View(d, rules, self._emit) for d in (1, -1)}
        self.recent: deque[Event] = deque(maxlen=200)

    def _emit(self, e: Event) -> None:
        self.recent.append(e)
        self.on_event(e)

    def _each(self, method: str, bar: Bar) -> list:
        now = bar.t + {"on_h4": H4, "on_h1": H1, "on_m15": M15, "on_m5": M5}[method]
        out = []
        for d, v in self.views.items():
            v.now = now
            out += getattr(v, method)(bar if d > 0 else mirror(bar)) or []
        return out

    def on_h4(self, bar: Bar) -> None:
        self._each("on_h4", bar)

    def on_h1(self, bar: Bar) -> None:
        self._each("on_h1", bar)

    def on_m15(self, bar: Bar, gate: Gate) -> None:
        """ต้องป้อนแท่ง H4/H1 ที่ปิดแล้ว ณ เวลาปิดของแท่งนี้ก่อนเสมอ"""
        self._resolve(self._each("on_m15", bar), gate)

    def on_m5(self, bar: Bar, gate: Gate) -> None:
        """ต้องป้อนแท่ง M15 ที่ปิดพร้อมกันก่อน"""
        self._resolve(self._each("on_m5", bar), gate)

    def _resolve(self, cands: list[Candidate], gate: Gate) -> None:
        def done(c, *a):
            self.views[c.signal.dir].finalize(c, *a)

        active = []
        for c in cands:
            if c.signal.setup in self.r.enabled_setups:
                active.append(c)
            else:
                done(c, FAIL_OTHER, [f"ปิด Setup {c.signal.setup}"], "")
        if not active:
            return
        if gate.position_open():  # P3 ตรวจก่อน G4/G8
            for c in active:
                done(c, FAIL_OTHER, ["P3"], f"Setup {c.signal.setup} ครบเงื่อนไขแต่มีออเดอร์เปิดอยู่ ปล่อยผ่าน")
            return
        active.sort(key=lambda c: (c.signal.setup, c.order))
        chosen, *rest = active
        for c in rest:
            done(c, FAIL_OTHER, ["G7:แพ้ลำดับ Setup"], f"Setup {c.signal.setup} ไม่ถูกเลือก (ใช้ Setup {chosen.signal.setup})")
        res = gate.try_open(chosen.signal)
        done(chosen, res.status, res.codes, res.text)

    def snapshot(self, tick: float) -> dict:
        """สถานะย่อสำหรับ decision log"""
        def trend(s):
            return {1: "ขาขึ้น", -1: "ขาลง", 0: "ไม่ชัดเจน"}[s.trend()]

        buy = self.views[1]
        out = {"H4": trend(buy.h4), "H1": trend(buy.h1), "M15": trend(buy.m15), "zones": [], "plans": []}
        for v in self.views.values():
            side = "Buy" if v.dir > 0 else "Sell"
            for z in v.zones.values():
                if z.state != "retired":
                    lo, hi = sorted((v.price(z.lo) * tick, v.price(z.hi) * tick))
                    out["zones"].append({"side": side, "id": z.id, "lo": round(lo, 3), "hi": round(hi, 3), "avail_t": z.avail_t, "state": z.state})
            i = v.m15.i
            for p in v.pullbacks:
                need = f"{v.letter('B4')} ไม่ผ่าน: ยังไม่มี Sweep" if p.sweep is None else f"{v.letter('B5')} ไม่ผ่าน: ยังไม่มีแท่งยืนยัน"
                out["plans"].append({"side": side, "setup": 1 if v.dir > 0 else 2, "id": p.id, "waiting": need, "bars": i - p.start})
            for p in v.retests:
                need = "T4 ไม่ผ่าน: ยังไม่กลับมาแตะโซน" if p.touch is None else "T5 ไม่ผ่าน: ยังไม่มีแท่งปฏิเสธ"
                out["plans"].append({"side": side, "setup": 4, "id": p.id, "waiting": need, "bars": i - (p.touch or p.brk)})
            for p in v.gaps:
                out["plans"].append({"side": side, "setup": GAP, "id": p.id, "waiting": "F3: รอแท่งยืนยัน", "bars": i - p.ret})
            for p in v.reversals:
                need = "V4: รอ CHoCH" if p.choch is None else "V5: รอราคากลับเข้า FVG" if p.ret is None else "V6: รอแท่งยืนยัน"
                out["plans"].append({"side": side, "setup": 5, "id": p.id, "waiting": need, "bars": i - (p.ret or p.choch or p.sweep)})
        return out
