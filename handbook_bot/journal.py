"""Decision log (JSON Lines) และ Trading Journal ตามแบบฟอร์ม B.7

    python -m handbook_bot.journal     สรุปรายสัปดาห์"""
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, load

COLUMNS = ["วัน · เวลา", "Setup", "Entry", "SL", "TP", "Lot", "ผล (R)", "ผล (USD)", "ตามแผน", "อารมณ์ / หมายเหตุ"]


class Journal:
    def __init__(self, folder: Path):
        self.dir = folder
        folder.mkdir(parents=True, exist_ok=True)

    def log(self, event: str, **data) -> None:
        row = {"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event, **data}
        with open(self.dir / "decisions.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    def trade(self, opened: int, setup: str, entry: float, sl: float, tp: float, lot: float, r: float, usd: float, as_planned: str, note: str) -> None:
        path = self.dir / "journal.csv"
        new = not path.exists()
        with open(path, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(COLUMNS)
            w.writerow([datetime.fromtimestamp(opened, timezone.utc).strftime("%Y-%m-%d %H:%M"), setup, entry, sl, tp, lot, round(r, 2), round(usd, 2), as_planned, note])


def weekly(folder: Path) -> str:
    weeks: dict = defaultdict(lambda: {"trades": [], "days": set(), "traded": set()})
    path = folder / "decisions.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["event"] == "bar":
                d = datetime.fromtimestamp(row["t"], timezone.utc)
                weeks[d.strftime("%G-W%V")]["days"].add(d.date())
    path = folder / "journal.csv"
    if path.exists():
        for row in csv.DictReader(open(path, encoding="utf-8-sig", newline="")):
            d = datetime.fromisoformat(row[COLUMNS[0]])
            weeks[d.strftime("%G-W%V")]["trades"].append(row)
            weeks[d.strftime("%G-W%V")]["traded"].add(d.date())
    out = ["| สัปดาห์ | ออเดอร์ | ชนะ/แพ้ | ผลรวม (R) | ทำตามแผน | วันที่ไม่มีออเดอร์ |", "|---|---|---|---|---|---|"]
    for w, v in sorted(weeks.items()):
        t, rs = v["trades"], [float(x["ผล (R)"]) for x in v["trades"]]
        ok = f"{sum(x['ตามแผน'] == '✓' for x in t) / len(t):.0%}" if t else "–"
        out.append(f"| {w} | {len(t)} | {sum(r > 0 for r in rs)}/{sum(r < 0 for r in rs)} | {sum(rs):+.2f} | {ok} | {len(v['days'] - v['traded'])} |")
    return "\n".join(out)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(weekly(ROOT / load(live=True)["files"]["runtime_dir"]))
