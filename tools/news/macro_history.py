"""config/events.toml [macro] の FRED 系列の履歴を保存する（バックテスト用）。
実行: python -m tools.news.macro_history"""
import sys
from datetime import date
from functools import lru_cache

import pandas as pd

from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT

from . import fred
from .config import load_events_config

HISTORY_PATH = REPO_ROOT / "data" / "macro" / "fred.parquet"
HISTORY_START = date(2022, 1, 1)


def update_macro_history(cfg: dict) -> pd.DataFrame:
    rows = [
        {"series": spec["id"], "date": d, "value": v}
        for spec in cfg["macro"]["series"]
        for d, v in fred.series_observations(cfg, spec["id"], HISTORY_START)
    ]
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"])
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(HISTORY_PATH, index=False)
    load_macro_history.cache_clear()
    return frame


@lru_cache(maxsize=1)
def load_macro_history() -> pd.DataFrame:
    if not HISTORY_PATH.exists():
        raise FileNotFoundError(f"{HISTORY_PATH} がない。python -m tools.news.macro_history を先に実行する")
    return pd.read_parquet(HISTORY_PATH)


def main() -> int:
    use_utf8_output()
    frame = update_macro_history(load_events_config())
    print(frame.groupby("series")["date"].agg(["count", "min", "max"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
