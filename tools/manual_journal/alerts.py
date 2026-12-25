"""เตือนเมื่อความเสี่ยงเกินเพดานหรือไม้ไม่มี SL · แค่เตือน ไม่แตะออเดอร์"""
from .reader import LivePosition


def find_alerts(positions: list[LivePosition], limits: dict) -> dict[tuple, tuple[float, str]]:
    """คีย์ → (ระดับความเสี่ยง %, ข้อความ)"""
    per_trade, total_limit = limits["risk_per_trade_pct"], limits["max_total_risk_pct"]
    out = {}
    for p in positions:
        name = f"{p.side} {p.lots:g} {p.symbol} ที่ {p.entry:g}"
        if not p.sl:
            out[("no_sl", p.id)] = (0.0, f"{name}: ยังไม่ได้ตั้ง SL จึงไม่มีขีดจำกัดการขาดทุน")
        elif p.risk_pct is None:
            out[("unknown", p.id)] = (0.0, f"{name}: คำนวณความเสี่ยงไม่ได้")
        elif p.risk_pct > per_trade:
            out[("trade", p.id)] = (p.risk_pct, f"{name}: เสี่ยง {p.risk_pct:.2f}% ({p.risk_usd:,.2f} USD) เกินเพดาน {per_trade:g}% ต่อไม้")
    known = [p for p in positions if p.risk_pct is not None]
    total = sum(p.risk_pct for p in known)
    if len(known) > 1 and total > total_limit:
        out[("total",)] = (total, f"ไม้ที่เทรดเองเปิดอยู่ {len(known)} ไม้ เสี่ยงรวม {total:.2f}% ({sum(p.risk_usd for p in known):,.2f} USD) เกินเพดานรวม {total_limit:g}%")
    return out


class AlertTracker:
    """เตือนครั้งเดียวต่อเรื่อง · เตือนซ้ำเมื่อเสี่ยงเพิ่มขึ้นชัดเจน หรือหายไปแล้วกลับมาเกินใหม่"""

    def __init__(self, no_sl_grace: float, repeat_factor: float):
        self.grace, self.factor = no_sl_grace, repeat_factor
        self.since: dict[tuple, float] = {}
        self.sent: dict[tuple, float] = {}

    def update(self, alerts: dict[tuple, tuple[float, str]], now: float) -> list[str]:
        for gone in self.since.keys() - alerts.keys():
            del self.since[gone]
            self.sent.pop(gone, None)
        messages = []
        for key, (level, text) in alerts.items():
            first = self.since.setdefault(key, now)
            if key[0] == "no_sl" and now - first < self.grace:
                continue
            if key not in self.sent or level > self.sent[key] * self.factor:
                self.sent[key] = level
                messages.append(text)
        return messages
