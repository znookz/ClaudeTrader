"""สรุปบทเรียน: ผลแยกตามชนิดสัญญาณ แนว เทรนด์ M15 ฝั่ง และชั่วโมง"""
import csv
from pathlib import Path

GROUPS = ("setup", "level", "trend", "side", "reason", "hour")
# น้อยกว่านี้อ่านอะไรไม่ได้
MIN_TRADES = 30


def _line(name: str, rows: list[dict]) -> str:
    r = [float(x["r"]) for x in rows]
    n = len(r)
    win = sum(v > 0 for v in r) / n
    mean = sum(r) / n
    se = (sum((v - mean) ** 2 for v in r) / (n - 1) / n) ** 0.5 if n > 1 else 0.0
    usd = sum(float(x["pnl_usd"]) for x in rows)
    note = "  (น้อยเกินไป)" if n < MIN_TRADES else ""
    return f"  {name:<12} {n:>5} ไม้  ชนะ {win:>4.0%}  เฉลี่ย {mean:+.3f}R ±{se:.3f}  รวม {usd:+9.2f} USD{note}"


def summarize(path: Path) -> str:
    if not path.exists():
        return f"ยังไม่มีออเดอร์ที่ปิดแล้ว ({path})"
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return "ยังไม่มีออเดอร์ที่ปิดแล้ว"
    days = len({x["open_utc"][:10] for x in rows})
    out = [f"{rows[0]['open_utc'][:10]} ถึง {rows[-1]['open_utc'][:10]} · {days} วันที่มีออเดอร์ · {len(rows) / days:.1f} ไม้/วัน",
           _line("ทั้งหมด", rows)]
    for group in GROUPS:
        out.append(f"\nแยกตาม {group}:")
        keys = sorted({x[group] for x in rows}, key=lambda k: (len(k), k) if group == "hour" else (0, k))
        out += [_line(k, [x for x in rows if x[group] == k]) for k in keys]
    out.append("\nหมายเหตุ: ดูหลายกลุ่มพร้อมกัน บางกลุ่มจะดูดีเพราะบังเอิญ ถือเป็นแค่ข้อสังเกตไว้ทดสอบกับข้อมูลใหม่")
    return "\n".join(out)
