"""กติกาความเสี่ยง, ออเดอร์เสมือน (replay / dry-run) และไฟล์บันทึกผล"""
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .engine import DAY, LONG, Bar, Signal

COLUMNS = ["open_utc", "side", "setup", "level", "confluence", "trend", "hour", "entry", "sl", "tp",
           "close_utc", "exit", "reason", "pnl_usd", "r"]


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def utc_minute(t: float) -> int:
    return int(t % DAY) // 60


def stop_and_target(side: int, entry: float, stop: float, ocfg: dict) -> tuple[float, float] | None:
    """ปรับ SL ให้อยู่ในช่วงที่กำหนด แล้วตั้ง TP ตาม rr · None = ข้าม"""
    dist = (entry - stop) * side
    if dist <= 0 or dist > ocfg["max_stop"]:
        return None
    dist = max(dist, ocfg["min_stop"])
    return entry - side * dist, entry + side * dist * ocfg["rr"]


def entry_block(rcfg: dict, now: float, spread: float, day_start: float, day_pnl: float, open_risks: list[float],
                new_risk: float, last_entry_t: float) -> str:
    """เหตุผลที่ห้ามเข้า ("" = เข้าได้) · ความเสี่ยงทุกไม้ที่เปิดอยู่นับรวมกับขาดทุนของวัน"""
    minute = utc_minute(now)
    if minute > minutes(rcfg["last_entry_utc"]):
        return "session"
    if spread > rcfg["max_spread"]:
        return "spread"
    if len(open_risks) >= rcfg["max_open_positions"]:
        return "max_positions"
    if now - last_entry_t < rcfg["min_minutes_between_entries"] * 60:
        return "cooldown"
    limit = day_start * rcfg["daily_loss_limit_pct"] / 100
    if max(-day_pnl, 0.0) + sum(open_risks) + new_risk > limit:
        return "daily_loss_limit"
    return ""


def limit_hit(rcfg: dict, day_start: float, day_pnl: float) -> bool:
    return -day_pnl >= day_start * rcfg["daily_loss_limit_pct"] / 100


@dataclass
class Trade:
    open_t: float
    side: int
    setup: str
    level: str
    confluence: str
    trend: str
    entry: float
    sl: float
    tp: float
    risk_usd: float
    position_id: int = 0

    @classmethod
    def from_signal(cls, sig: Signal, t: float, entry: float, sl: float, tp: float, risk_usd: float, position_id: int = 0):
        return cls(t, sig.side, sig.setup, sig.level, sig.confluence, sig.trend, entry, sl, tp, risk_usd, position_id)


def append_trade(path: Path, tr: Trade, close_t: float, exit_price: float, reason: str, pnl: float) -> None:
    def stamp(t):
        return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLUMNS)
        w.writerow([stamp(tr.open_t), "BUY" if tr.side == LONG else "SELL", tr.setup, tr.level, tr.confluence, tr.trend,
                    utc_minute(tr.open_t) // 60, round(tr.entry, 3), round(tr.sl, 3), round(tr.tp, 3), stamp(close_t),
                    round(exit_price, 3), reason, round(pnl, 2), round(pnl / tr.risk_usd, 3)])


class PaperBook:
    """ออเดอร์เสมือน: ราคาแท่งคือ bid, Buy จ่าย spread ตอนเข้า, Sell จ่ายตอนออก, SL ก่อน TP ในแท่งเดียวกัน"""

    def __init__(self, cfg: dict, balance: float, contract: float, out: Path):
        self.cfg, self.balance, self.contract, self.out = cfg, balance, contract, out
        self.slip = cfg["replay"]["slippage"]
        self.open: list[Trade] = []
        self.pending: Signal | None = None
        self.day = None
        self.day_start = balance
        self.halted_day = None
        self.last_entry_t = -10**12
        self.blocked: dict[str, int] = {}

    def _close(self, tr: Trade, t: float, price: float, reason: str) -> None:
        pnl = (price - tr.entry) * tr.side * self.cfg["risk"]["lot"] * self.contract
        self.balance += pnl
        self.open.remove(tr)
        append_trade(self.out, tr, t, price, reason, pnl)

    def on_bar(self, bar: Bar) -> None:
        r, o = self.cfg["risk"], self.cfg["orders"]
        day = bar.t // DAY
        if day != self.day:
            for tr in list(self.open):  # ข้อมูลขาดช่วง flat: ปิดที่ราคาเปิดของวันใหม่
                self._close(tr, bar.t, bar.open + (bar.spread if tr.side < 0 else 0), "flat")
            self.day, self.day_start = day, self.balance
        units = r["lot"] * self.contract
        sig, self.pending = self.pending, None
        if sig and sig.t == bar.t and self.halted_day != day:  # เข้าที่ราคาเปิดของแท่งถัดไปเท่านั้น
            entry = bar.open + (bar.spread + self.slip if sig.side == LONG else -self.slip)
            levels = stop_and_target(sig.side, entry, sig.stop, o)
            why = "stop_out_of_range" if levels is None else entry_block(
                r, bar.t, bar.spread, self.day_start, self.balance - self.day_start,
                [t.risk_usd for t in self.open], abs(entry - levels[0]) * units, self.last_entry_t)
            if why:
                self.blocked[why] = self.blocked.get(why, 0) + 1
            else:
                self.open.append(Trade.from_signal(sig, bar.t, entry, levels[0], levels[1], abs(entry - levels[0]) * units))
                self.last_entry_t = bar.t
        flat = utc_minute(bar.t) >= minutes(r["flat_utc"])
        for tr in list(self.open):
            if flat:
                self._close(tr, bar.t, bar.open + (bar.spread + self.slip if tr.side < 0 else -self.slip), "flat")
            elif tr.side == LONG:
                if bar.low <= tr.sl:
                    self._close(tr, bar.t, min(bar.open, tr.sl) - self.slip, "sl")
                elif bar.high >= tr.tp:
                    self._close(tr, bar.t, tr.tp, "tp")
            else:
                if bar.high + bar.spread >= tr.sl:
                    self._close(tr, bar.t, max(bar.open + bar.spread, tr.sl) + self.slip, "sl")
                elif bar.low + bar.spread <= tr.tp:
                    self._close(tr, bar.t, tr.tp, "tp")
        floating = sum((bar.close + (bar.spread if t.side < 0 else 0) - t.entry) * t.side * units for t in self.open)
        if self.halted_day != day and limit_hit(r, self.day_start, self.balance - self.day_start + floating):
            self.halted_day = day
            for tr in list(self.open):
                self._close(tr, bar.t + 60, bar.close + (bar.spread if tr.side < 0 else 0), "daily_limit")

    def to_dicts(self) -> list[dict]:
        return [asdict(t) for t in self.open]
