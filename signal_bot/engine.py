"""สัญญาณแบบเดียวกับ mql5/Indicators/CT_Signal.mq5 (แก้ที่หนึ่งต้องแก้อีกที่ด้วย)

คำนวณใหม่จากประวัติทุกแท่ง ไม่เก็บสถานะ: ผลจึงเหมือนกราฟเสมอ แม้หลังเน็ตหลุดหรือเปิดบอทใหม่"""
from collections import deque
from dataclasses import dataclass, field
from itertools import count

LONG, SHORT = 1, -1
WARMUP = 300  # เท่ากับ WARMUP ในอินดิเคเตอร์


@dataclass(frozen=True)
class Bar:
    t: int
    open: float
    high: float
    low: float
    close: float
    volume: int
    spread: float  # ดอลลาร์


@dataclass
class Signal:
    side: int
    signal_t: int  # แท่งที่ปิดแล้วเกิดสัญญาณ
    opened: int    # แท่งถัดไป = เวลาเข้า
    entry: float
    sl: float
    targets: list[float]
    cost: float
    number: int = 1  # สัญญาณที่ 1 ถึง max_open (เลขว่างที่น้อยที่สุดตอนเกิด)
    hits: int = 0
    active: bool = True
    hit_t: list[int] = field(default_factory=list)
    closed: int = 0


def check_exit(s: Signal, bar: Bar) -> None:
    """แท่งเป็นราคา bid: Buy ปิดที่ bid, Sell ปิดที่ ask · แตะ SL กับ TP ในแท่งเดียว = SL"""
    worst = bar.low if s.side == LONG else bar.high + s.cost
    best = bar.high if s.side == LONG else bar.low + s.cost
    if s.side * (worst - s.sl) <= 0:
        s.active, s.closed = False, bar.t
        return
    while s.hits < len(s.targets) and s.side * (best - s.targets[s.hits]) >= 0:
        s.hits += 1
        s.hit_t.append(bar.t)
    if s.hits == len(s.targets):
        s.active, s.closed = False, bar.t


def signals(bars: list[Bar], scfg: dict, ocfg: dict, every: bool = False) -> list[Signal]:
    """แท่งสุดท้ายคือแท่งที่ยังไม่ปิด (ใช้แค่เวลากับราคาเปิด) · สัญญาณใหม่คือตัวที่ opened == bars[-1].t
    every = True: ไม่ข้ามสัญญาณเพราะตัวเก่าค้างเต็ม (บอทนับช่องจากไม้ที่ถือจริงเอง)"""
    period, n_vol = scfg["rsi_period"], scfg["volume_bars"]
    upper, lower = scfg["rsi_upper"], scfg["rsi_lower"]
    up = down = 0.0
    rsi = 50.0
    volumes: deque = deque(maxlen=n_vol)
    out: list[Signal] = []
    active: list[Signal] = []
    for i in range(len(bars) - 1):
        bar = bars[i]
        if i:
            change = bar.close - bars[i - 1].close
            up += (max(change, 0.0) - up) / period
            down += (max(-change, 0.0) - down) / period
        prev, rsi = rsi, 100.0 * up / (up + down) if up + down > 0 else 50.0
        average = sum(volumes) / n_vol
        volumes.append(bar.volume)
        if i < WARMUP + n_vol:
            continue
        for s in active:
            check_exit(s, bar)
        active = [s for s in active if s.active]
        side = LONG if rsi > upper >= prev else SHORT if rsi < lower <= prev else 0
        if not side or (scfg["use_volume"] and bar.volume <= scfg["volume_level"] * average):
            continue
        if not every and len(active) >= scfg["max_open"]:  # ค้างเต็มแล้ว = ข้าม
            continue
        used = {s.number for s in active}
        entry = bars[i + 1].open + (bar.spread if side == LONG else 0.0)
        out.append(Signal(side, bar.t, bars[i + 1].t, entry, entry - side * ocfg["sl"],
                          [entry + side * d for d in ocfg["targets"]], bar.spread,
                          next(n for n in count(1) if n not in used)))
        active.append(out[-1])
    return out
