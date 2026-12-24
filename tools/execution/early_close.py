"""วันที่ตลาดปิดเร็ว (config/early_close.toml): หยุดเปิดไม้ใหม่ และปิดทุกไม้ก่อนตลาดปิด"""
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "config" / "early_close.toml"


def _reached(now_ts: float, key: str, path: Path | None) -> bool:
    cfg = tomllib.loads((path or CONFIG).read_text(encoding="utf-8"))
    now = datetime.fromtimestamp(now_ts, timezone.utc)
    close = cfg["close_utc"].get(now.date().isoformat())
    if close is None:
        return False
    end = datetime.fromisoformat(f"{now.date().isoformat()}T{close}+00:00")
    return now >= end - timedelta(minutes=cfg[key])


def entries_blocked(now_ts: float, path: Path | None = None) -> bool:
    return _reached(now_ts, "stop_entries_minutes_before", path)


def must_be_flat(now_ts: float, path: Path | None = None) -> bool:
    return _reached(now_ts, "flat_minutes_before", path)
