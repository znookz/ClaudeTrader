"""ตัวตรวจจับ D1–D10 (ตำราหัวข้อ 12.2) — pure code ไม่รู้จัก MT5 ใช้เฉพาะแท่งที่ปิดแล้ว

ราคาเป็น tick จำนวนเต็ม ทุกอย่างเขียนเป็นฝั่ง Buy ครั้งเดียว ฝั่ง Sell ใช้โค้ดเดียวกันกับแท่งที่กลับเครื่องหมาย
(`mirror`) ดังนั้น "Swing High" ของมุมมอง Sell คือ Swing Low จริง ฯลฯ"""
import heapq
from bisect import bisect_left
from dataclasses import dataclass
from typing import NamedTuple

UP, DOWN, UNCLEAR = 1, -1, 0


class Bar(NamedTuple):
    t: int  # เวลาเปิด (epoch วินาที, เวลา Server)
    o: int
    h: int
    l: int
    c: int
    spread: int = 0


def mirror(b: Bar) -> Bar:
    return Bar(b.t, -b.o, -b.l, -b.h, -b.c, b.spread)


def body_ratio(b: Bar) -> float:
    rng = b.h - b.l
    return abs(b.c - b.o) / rng if rng else 0.0


def d7_confirm(b: Bar, body_min: float) -> bool:
    """D7 (ฝั่ง Buy): Bullish และ body ÷ range ≥ BODY_MIN"""
    return b.c > b.o and body_ratio(b) >= body_min


def d5_sweep(b: Bar, ref_low: int) -> bool:
    """D5 (ด้านล่าง): Low ต่ำกว่า Swing Low อ้างอิง แต่ปิดสูงกว่า"""
    return b.l < ref_low < b.c


def d6_fvg(b1: Bar, b3: Bar) -> tuple[int, int] | None:
    """D6 Bullish FVG: L[3] > H[1] → [H[1], L[3]]"""
    return (b1.h, b3.l) if b3.l > b1.h else None


@dataclass
class Swing:
    idx: int
    price: int
    bar: Bar
    broken_idx: int | None = None  # แท่งแรกที่ "ปิด" เลยระดับนี้


@dataclass
class Zone:
    """โซน D9/D10 ในมุมมองฝั่ง Buy: ราคาลงมาหาโซน ขอบไกล = lo"""
    tf: str
    kind: str  # "a" = D9(ก) · "b" = D9(ข) · "fvg" = D10
    origin_t: int
    lo: int
    hi: int
    avail_t: int  # ใช้ได้กับแท่ง M15 ที่เปิดตั้งแต่เวลานี้
    state: str = "fresh"  # fresh → active/used/retired/unverifiable

    @property
    def id(self) -> str:
        return f"{self.tf}:{self.kind}:{self.origin_t}"


class Series:
    """แท่งที่ปิดแล้วของ Timeframe เดียว พร้อม D1–D4 แบบป้อนทีละแท่ง (ไม่มี look-ahead)"""

    def __init__(self, n: int, seconds: int):
        self.n, self.seconds = n, seconds
        self.bars: list[Bar] = []
        self.times: list[int] = []
        self.highs: list[Swing] = []
        self.lows: list[Swing] = []
        self._open_highs: list[tuple[int, int, Swing]] = []  # heap: ราคาต่ำสุดก่อน
        self._open_lows: list[tuple[int, int, Swing]] = []
        self.first_up: list[Swing | None] = []  # Swing High ล่าสุดที่แท่งนี้ปิดเหนือ "เป็นครั้งแรก" (D3/D4)
        self.below_low: list[int] = []  # idx ของ Swing Low ล่าสุดที่แท่งนี้ปิดต่ำกว่า, ไม่มี = -1
        self.last_broken_high: Swing | None = None  # D9(ก): Swing High ตัวล่าสุด (idx มากสุด) ที่ถูกปิดเหนือ

    @property
    def i(self) -> int:
        return len(self.bars) - 1

    def close_time(self, idx: int) -> int:
        return self.bars[idx].t + self.seconds

    def push(self, bar: Bar) -> None:
        if self.times and bar.t <= self.times[-1]:
            raise ValueError("เวลาแท่งไม่เรียงต่อเนื่อง")
        self.bars.append(bar)
        self.times.append(bar.t)
        i, n = self.i, self.n
        j = i - n
        if j - n >= 0:  # D1: ยืนยันเมื่อแท่งที่ j+n ปิด
            b = self.bars[j]
            around = self.bars[j - n:j] + self.bars[j + 1:i + 1]
            if all(b.h > x.h for x in around):
                s = Swing(j, b.h, b)
                self.highs.append(s)
                heapq.heappush(self._open_highs, (s.price, j, s))
            if all(b.l < x.l for x in around):
                s = Swing(j, b.l, b)
                self.lows.append(s)
                heapq.heappush(self._open_lows, (-s.price, j, s))
        first = None
        while self._open_highs and self._open_highs[0][0] < bar.c:
            s = heapq.heappop(self._open_highs)[2]
            s.broken_idx = i
            if s is self.highs[-1]:
                first = s
            if self.last_broken_high is None or s.idx > self.last_broken_high.idx:
                self.last_broken_high = s
        while self._open_lows and -self._open_lows[0][0] > bar.c:
            heapq.heappop(self._open_lows)[2].broken_idx = i
        self.first_up.append(first)
        self.below_low.append(self.lows[-1].idx if self.lows and bar.c < self.lows[-1].price else -1)

    def trend(self) -> int:
        """D2"""
        if len(self.highs) < 2 or len(self.lows) < 2:
            return UNCLEAR
        h1, h2 = self.highs[-2].price, self.highs[-1].price
        l1, l2 = self.lows[-2].price, self.lows[-1].price
        if h2 > h1 and l2 > l1:
            return UP
        if h2 < h1 and l2 < l1:
            return DOWN
        return UNCLEAR

    def zone_a(self, tf: str) -> Zone | None:
        """D9(ก): แนวต้านเดิมที่ถูกปิดเหนือ ใช้ได้เมื่อแท่งที่ปิดทะลุปิด"""
        s = self.last_broken_high
        return s and Zone(tf, "a", s.bar.t, max(s.bar.o, s.bar.c), s.bar.h, self.close_time(s.broken_idx))

    def zone_b(self, tf: str) -> Zone | None:
        """D9(ข): Swing Low ล่าสุด ใช้ได้เมื่อยืนยันแล้ว"""
        if not self.lows:
            return None
        s = self.lows[-1]
        return Zone(tf, "b", s.bar.t, s.bar.l, min(s.bar.o, s.bar.c), self.close_time(s.idx + self.n))

    def d10_zone(self, tf: str = "M15") -> Zone | None:
        """D10: แท่งล่าสุดเป็นแท่งที่ 3 ของ FVG ที่แท่งที่ 2 ปิดเลย Swing High ล่าสุดเป็นครั้งแรก (ไม่ตรวจ D2)"""
        i = self.i
        if i < 2 or self.first_up[i - 1] is None:
            return None
        gap = d6_fvg(self.bars[i - 2], self.bars[i])
        return gap and Zone(tf, "fvg", self.bars[i - 1].t, gap[0], gap[1], self.close_time(i))

    def index_from(self, t: int) -> int:
        """index ของแท่งแรกที่เปิดตั้งแต่เวลา t"""
        return bisect_left(self.times, t)

    def min_low(self, a: int, b: int) -> int:
        return min(x.l for x in self.bars[a:b + 1])

    def is_swing_high_at(self, price: int, a: int, b: int) -> bool:
        """มี Swing High ที่ยืนยันแล้วราคานี้ในช่วงแท่ง a..b หรือไม่"""
        for s in reversed(self.highs):
            if s.idx < a:
                return False
            if s.idx <= b and s.price == price:
                return True
        return False
