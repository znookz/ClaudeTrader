"""高インパクト経済指標の日程を取得し、blackout 判定を出す。
実行: python -m tools.news.event_calendar"""
import json
import sys
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from tools.data.config import REPO_ROOT

from . import fred
from .config import load_events_config

DAYS_PER_YEAR = 365
EVENTS_FILE = "events.json"
RISK_BLOCK = "block"
RISK_CAUTION = "caution"
RISK_CLEAR = "clear"


@dataclass
class Event:
    name: str
    impact: str
    time_utc: datetime


def event_time_utc(day: date, time_local: str, tz_name: str) -> datetime:
    """公表日 + 現地時刻 → UTC。夏時間は zoneinfo に任せる。"""
    hour, minute = (int(x) for x in time_local.split(":"))
    local = datetime.combine(day, time(hour, minute), tzinfo=ZoneInfo(tz_name))
    return local.astimezone(timezone.utc)


def load_events(path: Path) -> list[Event] | None:
    """events.json から Event を作る。ファイルがなければ None（指標リスク不明）。"""
    if not path.exists():
        return None
    return [
        Event(e["name"], e["impact"], datetime.fromisoformat(e["time_utc"]))
        for e in json.loads(path.read_text(encoding="utf-8"))
    ]


def build_events(cfg: dict, start: date, end: date) -> list[Event]:
    ccfg = cfg["calendar"]
    specs = ccfg["events"]
    ids = fred.resolve_release_ids(cfg, [s["release_name"] for s in specs])
    events = []
    for spec in specs:
        for day in fred.release_dates(cfg, ids[spec["release_name"]], start, end):
            events.append(Event(spec["name"], spec["impact"], event_time_utc(day, spec["time_local"], ccfg["timezone"])))
    return sorted(events, key=lambda e: e.time_utc)


def assess_event_risk(events: list[Event], now: datetime, cfg: dict) -> dict:
    """block = blackout 窓内 / caution = 窓外だが caution_days 以内に指標あり / clear = それ以外。"""
    ccfg = cfg["calendar"]
    before = timedelta(hours=ccfg["blackout_before_hours"])
    after = timedelta(hours=ccfg["blackout_after_hours"])
    caution_until = now + timedelta(days=ccfg["caution_days"])

    blocking = [
        e for e in events
        if e.impact in ccfg["blackout_impacts"] and e.time_utc - before <= now <= e.time_utc + after
    ]
    nearby = [e for e in events if now - after <= e.time_utc <= caution_until and e not in blocking]

    risk = RISK_BLOCK if blocking else RISK_CAUTION if nearby else RISK_CLEAR
    return {
        "event_risk": risk,
        "as_of_utc": now.isoformat(),
        "blocking": [_to_dict(e) for e in blocking],
        "upcoming": [_to_dict(e) for e in events if e.time_utc >= now][:10],
    }


def _to_dict(e: Event) -> dict:
    d = asdict(e)
    d["time_utc"] = e.time_utc.isoformat()
    return d


def main() -> int:
    cfg = load_events_config()
    ccfg = cfg["calendar"]
    today = datetime.now(timezone.utc).date()
    events = build_events(
        cfg,
        today - timedelta(days=DAYS_PER_YEAR * ccfg["history_years"]),
        today + timedelta(days=ccfg["lookahead_days"]),
    )

    out_dir = REPO_ROOT / ccfg["output_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / EVENTS_FILE).write_text(
        json.dumps([_to_dict(e) for e in events], indent=2), encoding="utf-8"
    )
    print(json.dumps(assess_event_risk(events, datetime.now(timezone.utc), cfg), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
