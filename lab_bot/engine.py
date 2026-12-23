"""หาสัญญาณ: โซนจาก M15/H1, จังหวะเข้าจาก M1 ใช้เฉพาะแท่งที่ปิดแล้ว
replay กับการรันสดใช้คลาสเดียวกัน ป้อนแท่งตามลำดับเวลาที่ปิด"""
from collections import deque
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from tools.analysis.levels import cluster_prices
from tools.strategy.swing_break_sd import DEMAND, detect_zone

LONG, SHORT = 1, -1
M1, M15, H1, DAY = 60, 900, 3600, 86400
# ลำดับความสำคัญเมื่อหลายโซนให้สัญญาณพร้อมกัน
KINDS = ("swing", "sd", "fvg", "key")


class Bar(NamedTuple):
    t: int  # เวลาเปิดแท่ง (epoch วินาที UTC)
    open: float
    high: float
    low: float
    close: float
    spread: float = 0.0  # ดอลลาร์


@dataclass
class Zone:
    kind: str
    lo: float
    hi: float
    side: int  # +1 แนวรับ, -1 แนวต้าน, 0 = ดูจากราคาปิดก่อนหน้า
    born: int
    key: str


@dataclass
class Signal:
    t: int  # เวลาปิดแท่ง M1 ที่ให้สัญญาณ
    side: int
    setup: str  # bounce | break
    level: str  # swing | sd | fvg | key
    zone_lo: float
    zone_hi: float
    stop: float
    confluence: str
    trend: str  # with | against | range (เทียบกับ swing M15)


class _Frame:
    """ATR (Wilder) และ swing ที่ยืนยันแล้วของ timeframe เดียว"""

    def __init__(self, window: int, atr_period: int, keep: int):
        self.w, self.n = window, atr_period
        self.bars: deque[Bar] = deque(maxlen=max(keep, 2 * window + 1))
        self.atr = 0.0
        self.highs: deque = deque(maxlen=200)  # (เวลาแท่ง, ราคา)
        self.lows: deque = deque(maxlen=200)
        self.count = 0

    def add(self, bar: Bar) -> None:
        prev = self.bars[-1].close if self.bars else bar.open
        tr = max(bar.high - bar.low, abs(bar.high - prev), abs(bar.low - prev))
        self.atr = tr if not self.count else self.atr + (tr - self.atr) / self.n
        self.count += 1
        self.bars.append(bar)
        size = 2 * self.w + 1
        if len(self.bars) < size:
            return
        seg = [self.bars[i] for i in range(-size, 0)]
        mid = seg[self.w]
        highs, lows = [b.high for b in seg], [b.low for b in seg]
        if mid.high == max(highs) and highs.count(mid.high) == 1:
            self.highs.append((mid.t, mid.high))
        if mid.low == min(lows) and lows.count(mid.low) == 1:
            self.lows.append((mid.t, mid.low))


class Engine:
    def __init__(self, cfg: dict):
        s = cfg["signals"]
        self.s, self.o = s, cfg["orders"]
        self.m1 = _Frame(s["swing_window_m1"], s["atr_period"], 10)
        self.m15 = _Frame(s["swing_window_m15"], s["atr_period"], s["base_max_bars"] + 4)
        self.h1 = _Frame(s["swing_window_h1"], s["atr_period"], 10)
        self.zones: list[Zone] = []  # fvg + sd
        self.key_levels: list[float] = []
        self.day = None
        self.day_hi = self.day_lo = 0.0
        self.prev_day: tuple[float, float] | None = None
        self.used: dict[str, int] = {}

    # ---------- แท่งใหญ่ ----------
    def add_h1(self, bar: Bar) -> None:
        self.h1.add(bar)
        day = bar.t // DAY
        if day != self.day:
            if self.day is not None:
                self.prev_day = (self.day_hi, self.day_lo)
            self.day, self.day_hi, self.day_lo = day, bar.high, bar.low
        else:
            self.day_hi, self.day_lo = max(self.day_hi, bar.high), min(self.day_lo, bar.low)
        n = self.s["key_lookback_pivots"]
        prices = [p for _, p in list(self.h1.highs)[-n:]] + [p for _, p in list(self.h1.lows)[-n:]]
        clusters = cluster_prices(prices, self.s["key_cluster_atr"] * self.h1.atr)
        self.key_levels = [c["price"] for c in clusters if c["touches"] >= self.s["key_min_touches"]]

    def add_m15(self, bar: Bar) -> None:
        s, f = self.s, self.m15
        atr_before = f.atr
        f.add(bar)
        max_age = s["zone_max_age_m15_bars"] * M15
        # โซนที่ถูกปิดทะลุหรือเก่าเกินไป ทิ้ง
        self.zones = [z for z in self.zones if bar.t - z.born <= max_age
                      and not (z.side == LONG and bar.close < z.lo) and not (z.side == SHORT and bar.close > z.hi)]
        if f.count <= s["atr_period"]:
            return
        bars = list(f.bars)
        if len(bars) >= 3:
            a, mid, c = bars[-3], bars[-2], bars[-1]
            body, gap_min = mid.close - mid.open, s["fvg_min_gap_atr"] * atr_before
            impulse = s["fvg_impulse_body_atr"] * atr_before
            if c.low - a.high >= gap_min and body >= impulse:
                self.zones.append(Zone("fvg", a.high, c.low, LONG, bar.t, f"fvg{bar.t}"))
            elif a.low - c.high >= gap_min and -body >= impulse:
                self.zones.append(Zone("fvg", c.high, a.low, SHORT, bar.t, f"fvg{bar.t}"))
        o, h, l, cl = (np.array([getattr(b, k) for b in bars]) for k in ("open", "high", "low", "close"))
        found = detect_zone(o, h, l, cl, atr_before, len(bars) - 1, s)
        if found:
            kind, lo, hi = found
            self.zones.append(Zone("sd", lo, hi, LONG if kind == DEMAND else SHORT, bar.t, f"sd{bar.t}"))

    def m15_trend(self) -> int:
        h, l = self.m15.highs, self.m15.lows
        if len(h) < 2 or len(l) < 2:
            return 0
        if h[-1][1] > h[-2][1] and l[-1][1] > l[-2][1]:
            return LONG
        if h[-1][1] < h[-2][1] and l[-1][1] < l[-2][1]:
            return SHORT
        return 0

    def _all_zones(self, price: float) -> list[Zone]:
        out = list(self.zones)
        if self.m15.highs:
            t, p = self.m15.highs[-1]
            out.append(Zone("swing", p, p, SHORT, t, f"swh{t}"))
        if self.m15.lows:
            t, p = self.m15.lows[-1]
            out.append(Zone("swing", p, p, LONG, t, f"swl{t}"))
        levels = list(self.key_levels) + list(self.prev_day or ())
        step = self.s["round_step"]
        base = price // step * step
        levels += [base, base + step]
        out += [Zone("key", p, p, 0, 0, f"key{p:.1f}") for p in levels]
        return out

    # ---------- แท่ง M1 ----------
    def add_m1(self, bar: Bar) -> Signal | None:
        prev = self.m1.bars[-1] if self.m1.bars else None
        self.m1.add(bar)
        s, atr = self.s, self.m1.atr
        if prev is None or self.m1.count <= s["atr_period"] or self.m15.count <= s["atr_period"]:
            return None
        close_t = bar.t + M1
        tol, brk = s["touch_atr"] * atr, s["break_buffer_atr"] * atr
        rng = bar.high - bar.low
        found = []
        for z in self._all_zones(bar.close):
            if close_t - self.used.get(z.key, -10**12) < s["zone_cooldown_minutes"] * 60:
                continue
            side = z.side or (LONG if prev.close > z.hi else SHORT)
            # รับแนว: แตะโซนแล้วแท่งปิดกลับออกมา
            if side == LONG:
                bounce = (prev.close > z.hi and bar.low <= z.hi + tol and bar.close > z.hi and bar.close > bar.open
                          and bar.close - bar.low >= s["rejection_close_fraction"] * rng)
            else:
                bounce = (prev.close < z.lo and bar.high >= z.lo - tol and bar.close < z.lo and bar.close < bar.open
                          and bar.high - bar.close >= s["rejection_close_fraction"] * rng)
            if bounce:
                found.append((z, side, "bounce"))
                continue
            # เบรก: เฉพาะแนว swing และแนวสำคัญ
            if z.kind in ("swing", "key"):
                if (z.side != LONG) and prev.close <= z.hi and bar.close > z.hi + brk:
                    found.append((z, LONG, "break"))
                elif (z.side != SHORT) and prev.close >= z.lo and bar.close < z.lo - brk:
                    found.append((z, SHORT, "break"))
        if not found or len({side for _, side, _ in found}) > 1:  # สองฝั่งพร้อมกัน = ไม่ชัด ข้าม
            return None
        found.sort(key=lambda x: KINDS.index(x[0].kind))
        z, side, setup = found[0]
        buffer = self.o["sl_buffer_atr"] * atr
        if setup == "bounce":
            stop = min(bar.low, z.lo) - buffer if side == LONG else max(bar.high, z.hi) + buffer
        else:
            swings = self.m1.lows if side == LONG else self.m1.highs
            ref = swings[-1][1] if swings and (bar.close - swings[-1][1]) * side > 0 else (z.lo if side == LONG else z.hi)
            stop = ref - side * buffer
        for zz, _, _ in found:
            self.used[zz.key] = close_t
        trend = self.m15_trend()
        return Signal(close_t, side, setup, z.kind, z.lo, z.hi, stop, "+".join(sorted({x[0].kind for x in found})),
                      "range" if trend == 0 else "with" if trend == side else "against")
