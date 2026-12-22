from decimal import Decimal

from handbook_bot.config import Rules
from handbook_bot.detectors import Bar, Zone
from handbook_bot.engine import M15, OPENED, Engine, Outcome

TICK = 0.01
T0 = 1_700_006_400  # 2023-11-15 00:00 UTC


def tk(p):
    return round(p / TICK)


def rules(**kw):
    base = dict(swing_n=2, buffer=100, min_rr=Decimal("1.5"), body_min=0.5, tol=50, max_wait=12, range_min=12, level_lookback=48, h1_lookback=120)
    return Rules(**{**base, **kw})


def bar(k, o, h, l, c, sec=M15, t0=T0, spread=0):
    return Bar(t0 + k * sec, tk(o), tk(h), tk(l), tk(c), spread)


class Gate:
    """gate จำลอง: กำหนดผลและจดสัญญาณ"""

    def __init__(self, status=OPENED, busy=False):
        self.status, self.busy, self.signals = status, busy, []

    def position_open(self):
        return self.busy

    def try_open(self, s):
        self.signals.append(s)
        return Outcome(self.status, [] if self.status == OPENED else [self.status])


class Rig:
    """Engine ที่กำหนดทิศ H4/H1 เองได้ ป้อน M15 เป็น (o,h,l,c)"""

    def __init__(self, h4=1, h1=1, gate=None, **kw):
        self.ev = []
        self.e = Engine(rules(**kw), self.ev.append)
        self.gate = gate or Gate()
        self.k = 0
        self.direction(h4, h1)

    def direction(self, h4, h1):
        for d, v in self.e.views.items():
            v.h4.trend = lambda d=d: d * h4
            v.h1.trend = lambda d=d: d * h1

    def zone(self, slot, lo, hi, d=1, avail=None, origin=1):
        """lo/hi = ราคาจริง"""
        a, b = sorted((d * tk(lo), d * tk(hi)))
        kind = "fvg" if slot == "FVG" else slot[-1]
        z = Zone(slot[:2] if slot != "FVG" else "M15", kind, origin, a, b, T0 + (self.k if avail is None else avail) * M15)
        self.e.views[d].zones[slot] = z
        return z

    def push(self, *rows):
        for r in rows:
            self.e.on_m15(bar(self.k, *r), self.gate)
            self.k += 1
        return self

    def codes(self, kind=None):
        return [e.code for e in self.ev if kind is None or e.kind == kind]

    @property
    def signals(self):
        return self.gate.signals


def flip(rows, pivot):
    """กลับด้านแท่งรอบราคา pivot เพื่อทดสอบฝั่งตรงข้าม"""
    return [(2 * pivot - o, 2 * pivot - l, 2 * pivot - h, 2 * pivot - c) for o, h, l, c in rows]


# ตัวอย่าง Buy ของตำรา 12.5: HH 2349.00, LH 2344.00, SwL 2334.60, LH 2337.60, Sweep 2332.80, ปิด 2338.20
BUY_ROWS = [
    (2336, 2338, 2335, 2337.5), (2337.5, 2341, 2337, 2340.5), (2340.5, 2345, 2340, 2344.5),
    (2344.5, 2349.00, 2344, 2346), (2346, 2347, 2341, 2342), (2342, 2343, 2338.5, 2339),
    (2339, 2344.00, 2338.8, 2341), (2341, 2341.5, 2337, 2337.5), (2337.5, 2337.8, 2335.5, 2336),
    (2336, 2336.8, 2334.60, 2336.4), (2336.4, 2337.0, 2335.4, 2336.8), (2336.8, 2337.60, 2335.6, 2336.0),
    (2336.0, 2336.9, 2335.2, 2335.6), (2335.6, 2336.7, 2334.9, 2336.2),
]
SWEEP = (2336.2, 2336.8, 2332.80, 2336.51)
CONFIRM = (2336.4, 2338.4, 2336.06, 2338.20)
