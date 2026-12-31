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
    stage: int = 0   # ขั้นของกฎใน exits.py
    end: str = ""    # tp / back_tp2 / back_tp1 / sl
    out: float = 0.0


def opposite_ok(scfg: dict, ocfg: dict, side: int, price: float, held: list[tuple[int, float]]) -> bool:
    """held = (ฝั่ง, ราคาของสัญญาณ) ของไม้ที่ค้างอยู่ · ไม้สวนทางเข้าได้เมื่อราคาเข้าอยู่ระหว่าง TP1 ถึง TP2
    ของทุกไม้ฝั่งตรงข้าม (ราคาเข้าของไม้ใหม่ = ราคาฝั่งปิดของไม้เดิมพอดี) · ฝั่งเดียวกันไม่จำกัด"""
    tp1, tp2 = ocfg["targets"][:2]
    return not scfg["opposite_between_tp"] or all(
        s == side or tp1 - 1e-6 <= s * (price - entry) <= tp2 + 1e-6 for s, entry in held)


def same_side_ok(scfg: dict, side: int, waiting: list[int]) -> bool:
    """waiting = ฝั่งของไม้ที่ค้างอยู่และยังไม่ถึง TP2 · ไม้ฝั่งเดียวกันเปิดเพิ่มได้เมื่อไม้ฝั่งนั้นถึง TP2 ครบทุกไม้แล้ว"""
    return not scfg["same_side_after_tp2"] or side not in waiting


def check_exit(s: Signal, bar: Bar, near: float | None = None) -> None:
    """แท่งเป็นราคา bid: Buy ปิดที่ bid, Sell ปิดที่ ask · แตะ SL กับ TP ในแท่งเดียว = SL
    near = [exits] near_tp3 (None = ถือถึง TP3 หรือ SL เดิม) · แท่งที่เพิ่งเลื่อนขั้นดูราคาปิดของแท่ง เหมือน replay"""
    ask = 0.0 if s.side == LONG else s.cost
    worst = bar.low if s.side == LONG else bar.high + ask
    best = bar.high if s.side == LONG else bar.low + ask

    def finish(end: str, price: float) -> None:
        s.active, s.closed, s.end, s.out = False, bar.t, end, price

    level = s.targets[s.stage - 1] if s.stage else s.sl
    if s.side * (worst - level) <= 0:
        gapped = s.side * (bar.open + ask - level) < 0  # เปิดเลยไปแล้ว = ได้ราคาเปิด
        finish(f"back_tp{s.stage}" if s.stage else "sl", bar.open + ask if gapped else level)
        return
    while s.hits < len(s.targets) and s.side * (best - s.targets[s.hits]) >= 0:
        s.hits += 1
        s.hit_t.append(bar.t)
    if s.hits == len(s.targets):
        finish("tp", s.targets[-1])
        return
    if near is None:
        return
    stage = 2 if s.side * (best - s.entry) >= near else 1 if s.hits >= 2 else 0
    if stage > s.stage:
        s.stage, level = stage, s.targets[stage - 1]
        if s.side * (bar.close + ask - level) <= 0:
            finish(f"back_tp{stage}", level)


def signals(bars: list[Bar], scfg: dict, ocfg: dict, every: bool = False, xcfg: dict | None = None) -> list[Signal]:
    """แท่งสุดท้ายคือแท่งที่ยังไม่ปิด (ใช้แค่เวลากับราคาเปิด) · สัญญาณใหม่คือตัวที่ opened == bars[-1].t
    every = True: ไม่ข้ามสัญญาณเพราะตัวเก่าที่ค้างอยู่ (เต็ม หรือสวนทางใกล้เกินไป) บอทตรวจกับไม้ที่ถือจริงเอง
    xcfg = [exits]: สัญญาณจบตามกฎหลัง TP2 เหมือนตารางของอินดิเคเตอร์ (None = ถือถึง TP3 หรือ SL)"""
    near = xcfg["near_tp3"] if xcfg and xcfg["enabled"] else None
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
            check_exit(s, bar, near)
        active = [s for s in active if s.active]
        side = LONG if rsi > upper >= prev else SHORT if rsi < lower <= prev else 0
        if not side or (scfg["use_volume"] and bar.volume <= scfg["volume_level"] * average):
            continue
        if not every and len(active) >= scfg["max_open"]:  # ค้างเต็มแล้ว = ข้าม
            continue
        entry = bars[i + 1].open + (bar.spread if side == LONG else 0.0)
        if not every and not opposite_ok(scfg, ocfg, side, entry, [(s.side, s.entry) for s in active]):
            continue
        if not every and not same_side_ok(scfg, side, [s.side for s in active if s.hits < 2]):
            continue
        used = {s.number for s in active}
        out.append(Signal(side, bar.t, bars[i + 1].t, entry, entry - side * ocfg["sl"],
                          [entry + side * d for d in ocfg["targets"]], bar.spread,
                          next(n for n in count(1) if n not in used)))
        active.append(out[-1])
    return out
