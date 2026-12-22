"""ไฟล์ข่าว config/handbook_news.csv: datetime,timezone,event,source

- ผู้ใช้เพิ่มแถวข่าวเองได้ (event ชื่ออะไรก็ได้ ทุกแถว = พักช่วงนั้น)
- `python -m handbook_bot.news import` ดึงข่าวผลกระทบสูง (CPI/NFP/FOMC) จากปฏิทินของโปรเจกต์ (BLS/Fed/FRED)
- `python -m handbook_bot.news check`  ตรวจรูปแบบไฟล์และความครอบคลุม
โปรแกรมไม่แต่งเวลาข่าวเอง"""
import csv
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import ROOT, load
from .risk import News

FIELDS = ["datetime", "timezone", "event", "source"]
PROJECT_EVENTS = ROOT / "data" / "events" / "events.json"
PROJECT_SOURCE = "project-calendar"


def read_csv(path: Path) -> list[tuple[int, str, str]]:
    """คืน (epoch UTC, ชื่อข่าว, แหล่ง) แถวที่ผิดรูปแบบ = error พร้อมเลขบรรทัด"""
    out = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        if rd.fieldnames != FIELDS:
            raise ValueError(f"{path.name}: หัวตารางต้องเป็น {','.join(FIELDS)}")
        for n, row in enumerate(rd, 2):
            try:
                dt = datetime.fromisoformat(row["datetime"])
                if dt.tzinfo is not None:
                    raise ValueError("ใส่เขตเวลาในช่อง timezone เท่านั้น")
                if not row["event"].strip():
                    raise ValueError("ไม่มีชื่อข่าว")
                out.append((int(dt.replace(tzinfo=ZoneInfo(row["timezone"])).timestamp()), row["event"].strip(), row["source"] or ""))
            except Exception as e:
                raise ValueError(f"{path.name} บรรทัด {n}: {e}") from None
    return out


def load_news(cfg: dict, server_offset_s: int = 0) -> News:
    f = cfg["filters"]
    path = ROOT / cfg["files"]["news_csv"]
    rows = read_csv(path) if path.exists() else []
    return News([(t + server_offset_s, name) for t, name, _ in rows], f["news_blackout_min"], tuple(f["news_event_types"]), f["news_required"])


def import_project(cfg: dict) -> int:
    path = ROOT / cfg["files"]["news_csv"]
    keep = [r for r in read_csv(path) if r[2] != PROJECT_SOURCE] if path.exists() else []
    types = set(cfg["filters"]["news_event_types"])
    events = json.loads(PROJECT_EVENTS.read_text(encoding="utf-8"))
    rows = {(int(datetime.fromisoformat(e["time_utc"]).timestamp()), e["name"], PROJECT_SOURCE) for e in events if e["name"] in types}
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        for t, name, src in sorted(rows | set(keep)):
            w.writerow([datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M"), "UTC", name, src])
    return len(rows)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load()
    if sys.argv[1:] == ["import"]:
        print(f"นำเข้าข่าว {import_project(cfg)} รายการ → {cfg['files']['news_csv']}")
    elif sys.argv[1:] != ["check"]:
        print(__doc__)
        return 2
    news = load_news(cfg)
    now = int(time.time())
    for t, name in news.upcoming(now, 5):
        print(datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), name)
    miss = news.missing(now)
    print("ครอบคลุมวันนี้ครบ" if not miss else f"ไม่ครอบคลุม: {', '.join(miss)} → บอทจะไม่เปิดออเดอร์")
    return 0 if not miss else 1


if __name__ == "__main__":
    raise SystemExit(main())
