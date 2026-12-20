import difflib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from tools.data.fetch import load_env

CLOSE_MATCH_COUNT = 5
RELEASES_PAGE_LIMIT = 1000
NO_VALUE_MARK = "."


def api_key(cfg: dict) -> str:
    load_env()
    env_name = cfg["fred"]["api_key_env"]
    key = os.environ.get(env_name, "")
    if not key:
        raise RuntimeError(f".env に {env_name} が未設定")
    return key


def get_json(cfg: dict, path: str, params: dict) -> dict:
    """FRED API を呼ぶ。エラーメッセージに API キー入りの URL を含めない。"""
    query = urllib.parse.urlencode({**params, "api_key": api_key(cfg), "file_type": "json"})
    url = f"{cfg['fred']['base_url']}/{path}?{query}"
    try:
        with urllib.request.urlopen(url, timeout=cfg["fred"]["timeout_seconds"]) as res:
            return json.load(res)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"FRED API エラー {path}: HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"FRED 接続失敗 {path}: {e.reason}") from None


def resolve_release_ids(cfg: dict, release_names: list[str]) -> dict[str, int]:
    """release 名（完全一致）から release_id を引く。見つからなければ近い候補を示して失敗する。"""
    releases = get_json(cfg, "releases", {"limit": RELEASES_PAGE_LIMIT})["releases"]
    by_name = {r["name"]: r["id"] for r in releases}
    out = {}
    for name in release_names:
        if name not in by_name:
            close = difflib.get_close_matches(name, by_name, n=CLOSE_MATCH_COUNT)
            raise KeyError(f"FRED release が見つからない: {name!r}。近い候補: {close}")
        out[name] = by_name[name]
    return out


def release_dates(cfg: dict, release_id: int, start: date, end: date) -> list[date]:
    """start〜end の公表日（予定日を含む）。"""
    data = get_json(
        cfg,
        "release/dates",
        {
            "release_id": release_id,
            "realtime_start": start.isoformat(),
            "realtime_end": end.isoformat(),
            "include_release_dates_with_no_data": "true",
            "sort_order": "asc",
            "limit": 10000,
        },
    )
    dates = (date.fromisoformat(d["date"]) for d in data.get("release_dates", []))
    return [d for d in dates if start <= d <= end]


def series_observations(cfg: dict, series_id: str, start: date) -> list[tuple[date, float]]:
    """欠損（'.'）を除いた (日付, 値) を昇順で返す。"""
    data = get_json(
        cfg,
        "series/observations",
        {"series_id": series_id, "observation_start": start.isoformat(), "sort_order": "asc"},
    )
    return [
        (date.fromisoformat(o["date"]), float(o["value"]))
        for o in data["observations"]
        if o["value"] != NO_VALUE_MARK
    ]
