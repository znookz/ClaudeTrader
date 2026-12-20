"""高インパクト経済指標の日程を取得し、blackout 判定を出す。
実行: python -m tools.news.event_calendar"""
import json
import sys
from collections import Counter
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


def assert_plausible_counts(events: list[Event], max_per_year: int) -> None:
    """同じ指標が 1 年に多すぎる = 取得元が『毎日』の日付を返している。blackout が常時になるので止める。"""
    counts = Counter((e.name, e.time_utc.year) for e in events)
    too_many = {f"{name} {year}": n for (name, year), n in counts.items() if n > max_per_year}
    if too_many:
        raise ValueError(f"1 年あたりの件数が異常（日次の日付が混ざっている疑い）: {too_many}")


def build_events(cfg: dict, start: date, end: date) -> list[Event]:
    """specs は release_name（FRED の公表日。過去と公表済み分）と dates（公式スケジュールの固定日付。将来分や FOMC）の
    どちらか、または両方を持つ。FRED は『実施済み』の日付しか返さないので、将来の NFP/CPI は dates で補う。"""
    ccfg = cfg["calendar"]
    specs = ccfg["events"]
    names = [s["release_name"] for s in specs if "release_name" in s]
    ids = fred.resolve_release_ids(cfg, names) if names else {}
    events = []
    for spec in specs:
        days = set()
        if "release_name" in spec:
            days |= set(fred.release_dates(cfg, ids[spec["release_name"]], start, end))
        if "dates" in spec:  # 固定日付（公式スケジュール）。FRED と併用する場合は和集合
            days |= {d for d in (date.fromisoformat(x) for x in spec["dates"]) if start <= d <= end}
        for day in sorted(days):
            events.append(Event(spec["name"], spec["impact"], event_time_utc(day, spec["time_local"], ccfg["timezone"])))
    assert_plausible_counts(events, ccfg["max_events_per_year"])
    return sorted(events, key=lambda e: e.time_utc)


def coverage_gaps(events: list[Event], now: datetime, ccfg: dict) -> list[str]:
    """blackout 対象の指標で、coverage_warn_days 先までの日付が 1 件もない種類（= スケジュールが途切れている）。"""
    horizon = now + timedelta(days=ccfg["coverage_warn_days"])
    latest = {}
    for e in events:
        if e.impact in ccfg["blackout_impacts"]:
            latest[e.name] = max(latest.get(e.name, e.time_utc), e.time_utc)
    return sorted(name for name, t in latest.items() if t < horizon)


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
        "coverage_gaps": coverage_gaps(events, now, ccfg),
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
