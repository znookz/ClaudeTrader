import json
from pathlib import Path

import pandas as pd

BARS_FILE_SUFFIX = ".parquet"
SYMBOL_INFO_FILE = "symbol_info.json"


def bars_path(base: Path, symbol: str, timeframe: str) -> Path:
    return base / symbol / f"{timeframe}{BARS_FILE_SUFFIX}"


def load_bars(base: Path, symbol: str, timeframe: str) -> pd.DataFrame | None:
    path = bars_path(base, symbol, timeframe)
    return pd.read_parquet(path) if path.exists() else None


def merge_bars(existing: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    """time キーでマージ。重複は新しい方を優先。"""
    merged = new if existing is None else pd.concat([existing, new])
    return (
        merged.drop_duplicates(subset="time", keep="last")
        .sort_values("time")
        .reset_index(drop=True)
    )


def write_bars(base: Path, symbol: str, timeframe: str, df: pd.DataFrame) -> Path:
    path = bars_path(base, symbol, timeframe)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    return path


def last_bar_time(base: Path, symbol: str, timeframe: str) -> pd.Timestamp | None:
    df = load_bars(base, symbol, timeframe)
    return None if df is None or df.empty else df["time"].iloc[-1]


def save_symbol_info(base: Path, symbol: str, info: dict) -> Path:
    path = base / symbol / SYMBOL_INFO_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
