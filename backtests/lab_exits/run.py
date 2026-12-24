"""python -m backtests.lab_exits.run : กติกาปิดก่อน A/B/C เทียบกับแบบไม่แตะ บนไม้ชุดเดียวกันของ lab_bot (ดู spec.md)

อ่านข้อมูลจาก MT5 อย่างเดียว ไม่ส่งออเดอร์"""
import argparse
import csv
import json
import tempfile
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from lab_bot.__main__ import CONFIG, Feeder, rates
from lab_bot.book import PaperBook, minutes, utc_minute
from lab_bot.engine import DAY, LONG, Engine
from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT

SETS = {"loss": ("hold", "A", "B", "C"), "profit": ("hold", "D", "E", "F")}


def pivots(bars, window: int):
    """swing ที่ยืนยันแล้ว แยกตามแท่งที่ยืนยัน: {index ยืนยัน: (index ของ pivot, ราคา)} (นิยามเดียวกับ Engine)"""
    lows, highs = {}, {}
    for j in range(2 * window, len(bars)):
        seg = bars[j - 2 * window:j + 1]
        mid = seg[window]
        lo, hi = [b.low for b in seg], [b.high for b in seg]
        if mid.low == min(lo) and lo.count(mid.low) == 1:
            lows[j] = (j - window, mid.low)
        if mid.high == max(hi) and hi.count(mid.high) == 1:
            highs[j] = (j - window, mid.high)
    return lows, highs


def resolve(bars, start: int, trade: dict, rule: str, lows: dict, highs: dict, slip: float, flat: int,
            be_r: float, tp_r: float = 1.0, lock_r: float = 0.5):
    """(ราคาออก, เหตุผล, index แท่งที่ออก) ของไม้ที่เข้าที่ราคาเปิดของ bars[start] · None = ข้อมูลหมดก่อนจบ"""
    side, entry, sl, tp = trade["side"], trade["entry"], trade["sl"], trade["tp"]
    risk = abs(entry - sl)
    day = bars[start].t // DAY
    if rule == "D":  # TP ใกล้ขึ้น
        tp = entry + side * tp_r * risk
    swing = None
    pending = moved = False
    for j in range(start, len(bars)):
        b = bars[j]
        ask_add = b.spread if side < 0 else 0.0  # Sell ปิดที่ ask
        if pending or b.t // DAY != day or utc_minute(b.t) >= flat:
            return b.open + ask_add - side * slip, "rule" if pending else "flat", j
        if side == LONG:
            if b.low <= sl:
                return min(b.open, sl) - slip, "be" if moved else "sl", j
            if b.high >= tp:
                return tp, "tp", j
        else:
            if b.high + b.spread >= sl:
                return max(b.open + b.spread, sl) + slip, "be" if moved else "sl", j
            if b.low + b.spread <= tp:
                return tp, "tp", j
        if rule in ("A", "E", "F"):
            found = (lows if side == LONG else highs).get(j)
            if found and found[0] >= start:
                swing = found[1]
            broken = swing is not None and (b.close - swing) * side < 0
            gain = (b.close + ask_add - entry) * side
            if rule == "A":
                pending = broken
            elif rule == "F":  # ตัดเฉพาะตอนที่ยังมีกำไรพอ
                pending = broken and gain >= lock_r * risk
            else:  # E: ถึง be_r แล้วเลื่อน SL มาทุน และตาม swing ที่สูงขึ้น
                best = b.high if side == LONG else b.low + b.spread
                if (best - entry) * side >= be_r * risk and (entry - sl) * side > 0:
                    sl, moved = entry, True
                if moved and swing is not None and (swing - sl) * side > 0:
                    sl = swing
        elif rule == "B":
            edge = trade["zone_lo"] if side == LONG else trade["zone_hi"]
            pending = (b.close - edge) * side < 0
        elif rule == "C" and not moved:
            best = b.high if side == LONG else b.low + b.spread
            if (best - entry) * side >= be_r * risk:
                sl, moved = entry, True
    return None


class Recorder(list):
    """แทน book.open เพื่อจดทุกไม้ที่ replay เปิด พร้อมสัญญาณที่ทำให้เข้า"""

    def __init__(self):
        super().__init__()
        self.signal = None
        self.index = 0
        self.entries: list[dict] = []

    def append(self, tr):
        super().append(tr)
        s = self.signal
        self.entries.append({"i": self.index, "t": tr.open_t, "side": tr.side, "entry": tr.entry, "sl": tr.sl,
                             "tp": tr.tp, "zone_lo": s.zone_lo, "zone_hi": s.zone_hi, "setup": s.setup})


def mean_t(values: list[float], days: list[int]):
    """(ค่าเฉลี่ย, se แบบจับกลุ่มรายวัน, t)"""
    n = len(values)
    mean = sum(values) / n
    by_day: dict[int, float] = {}
    for v, d in zip(values, days):
        by_day[d] = by_day.get(d, 0.0) + v - mean
    g = len(by_day)
    se = (sum(x * x for x in by_day.values()) * g / max(g - 1, 1)) ** 0.5 / n
    return mean, se, mean / se if se else 0.0


def stats(rows: list[dict], rule: str) -> dict:
    days = [x["day"] for x in rows]
    r = [x[rule] for x in rows]
    mean, se, t = mean_t(r, days)
    out = {"n": len(rows), "win": sum(v > 0 for v in r) / len(r), "mean_r": mean, "se": se, "t": t,
           "usd": sum(x[f"{rule}_usd"] for x in rows),
           "reasons": {k: sum(x[f"{rule}_why"] == k for x in rows) for k in ("tp", "sl", "be", "rule", "flat")}}
    if rule != "hold":
        out["diff_r"], out["diff_se"], out["diff_t"] = mean_t([x[rule] - x["hold"] for x in rows], days)
    return out


def main() -> None:
    use_utf8_output()
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="loss", choices=SETS)
    name = ap.parse_args().set
    rules, suffix = SETS[name], "" if name == "loss" else f"_{name}"
    lab = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    cfg = tomllib.loads((REPO_ROOT / "config" / "lab_exits.toml").read_text(encoding="utf-8"))

    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise SystemExit(f"ต่อ MT5 ไม่ได้: {mt5.last_error()}")
    try:
        sym, n = lab["run"]["symbol"], cfg["bars_m1"]
        info = mt5.symbol_info(sym)
        m1 = rates(mt5, sym, "M1", n, info.point)
        m15 = rates(mt5, sym, "M15", n // 15 + 8000, info.point)
        h1 = rates(mt5, sym, "H1", n // 60 + 2000, info.point)
    finally:
        mt5.shutdown()

    def epoch(date: str) -> float:
        return datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp()

    m1 = [b for b in m1 if b.t < epoch(cfg["end_date"])]
    contract = info.trade_contract_size
    units = lab["risk"]["lot"] * contract
    slip, flat = lab["replay"]["slippage"], minutes(lab["risk"]["flat_utc"])

    rec = Recorder()
    with tempfile.TemporaryDirectory() as tmp:
        book = PaperBook(lab, 1e9, contract, Path(tmp) / "replay.csv")
        book.open = rec
        index = {b.t: i for i, b in enumerate(m1)}
        for bar, sig in Feeder(Engine(lab)).feed(m1, m15, h1):
            rec.signal, rec.index = book.pending, index[bar.t]
            book.on_bar(bar)
            book.pending = sig

    lows, highs = pivots(m1, lab["signals"]["swing_window_m1"])
    rows = []
    for e in rec.entries:
        results = {k: resolve(m1, e["i"], e, k, lows, highs, slip, flat, cfg["be_trigger_r"], cfg["tp_r"],
                              cfg["lock_min_r"]) for k in rules}
        if any(v is None for v in results.values()):
            continue
        when = datetime.fromtimestamp(e["t"], timezone.utc)
        row = {"open_utc": when.strftime("%Y-%m-%d %H:%M"), "side": e["side"], "setup": e["setup"],
               "day": int(e["t"] // DAY), "year": str(when.year),
               "window": "old" if e["t"] < epoch(cfg["split_date"]) else "trial30"}
        for k, (price, why, _) in results.items():
            move = (price - e["entry"]) * e["side"]
            row[k], row[f"{k}_usd"], row[f"{k}_why"] = move / abs(e["entry"] - e["sl"]), move * units, why
        rows.append(row)

    report = {"first": rows[0]["open_utc"], "last": rows[-1]["open_utc"], "trades": len(rows), "rules": {}}
    for rule in rules:
        entry = {"pooled": stats(rows, rule)}
        for key in ("window", "year"):
            for value in sorted({x[key] for x in rows}):
                entry[value] = stats([x for x in rows if x[key] == value], rule)
        if rule != "hold":
            parts = [v for k, v in entry.items() if k != "pooled"]
            p = entry["pooled"]
            entry["better_than_hold"] = (p["diff_r"] > 0 and p["diff_t"] >= cfg["t_min"]
                                         and all(v["diff_r"] > 0 for v in parts))
        entry["profitable"] = entry["pooled"]["mean_r"] > 0 and entry["pooled"]["t"] >= cfg["t_min"]
        report["rules"][rule] = entry

    out = REPO_ROOT / cfg["out_dir"]
    (out / f"report{suffix}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    with open(out / f"trades{suffix}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print(f"{report['first']} ถึง {report['last']} · {report['trades']} ไม้")
    for rule, entry in report["rules"].items():
        print(f"\n== {rule}  better_than_hold={entry.get('better_than_hold', '-')}  profitable={entry['profitable']}")
        for name, s in entry.items():
            if isinstance(s, dict):
                diff = f"  diff {s['diff_r']:+.4f}R (t {s['diff_t']:+.2f})" if "diff_r" in s else ""
                print(f"  {name:<8} n={s['n']:>6} win {s['win']:.1%} mean {s['mean_r']:+.4f}R ±{s['se']:.4f} "
                      f"usd {s['usd']:+.0f}{diff}")
        print(f"  exits {entry['pooled']['reasons']}")


if __name__ == "__main__":
    main()
