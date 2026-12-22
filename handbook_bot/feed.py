"""ลำดับการป้อนแท่งชุดเดียว ใช้ทั้ง backtest, อุ่นเครื่อง และรันสด: H4 → H1 → M15 → M5 เฉพาะแท่งที่ปิดแล้ว ณ เวลา T"""
from .detectors import Bar
from .engine import H1, H4, M5, M15, Engine, Gate


class Feeder:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.pos = {"H4": 0, "H1": 0, "M15": 0}
        self.last = {"H4": -1, "H1": -1, "M15": -1, "M5": -1}

    def _higher(self, bars: dict[str, list[Bar]], t: int) -> None:
        for name, sec, push in (("H4", H4, self.engine.on_h4), ("H1", H1, self.engine.on_h1)):
            for b in self._new(name, bars[name], sec, t):
                push(b)

    def _new(self, name: str, seq: list[Bar], sec: int, t: int) -> list[Bar]:
        """แท่งใหม่ที่ปิดภายในเวลา t (seq เรียงตามเวลา อาจเป็นหน้าต่างที่เลื่อนได้เมื่อรันสด)"""
        out = []
        i = self.pos.get(name, 0)
        while i > 0 and (i > len(seq) or seq[i - 1].t > self.last[name]):
            i -= 1
        while i < len(seq) and seq[i].t + sec <= t:
            if seq[i].t > self.last[name]:
                out.append(seq[i])
                self.last[name] = seq[i].t
            i += 1
        self.pos[name] = i
        return out

    def step_m15(self, bars: dict[str, list[Bar]], b: Bar, gate: Gate) -> None:
        self._higher(bars, b.t + M15)
        self.engine.on_m15(b, gate)
        self.last["M15"] = b.t

    def step_m5(self, bars: dict[str, list[Bar]], b: Bar, gate: Gate) -> None:
        """โหมด M5: ป้อนแท่ง M15 ที่ปิดภายในเวลาปิดของแท่ง M5 นี้ก่อน (ยกเลิก/B5 ของ M15 มาก่อน)"""
        for m in self._new("M15", bars["M15"], M15, b.t + M5):
            self._higher(bars, m.t + M15)
            self.engine.on_m15(m, gate)
        self.engine.on_m5(b, gate)
        self.last["M5"] = b.t
