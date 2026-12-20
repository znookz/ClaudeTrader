import os
from datetime import datetime, timedelta, timezone

import pandas as pd

from .config import REPO_ROOT
from .timeutil import server_time_to_utc

ENV_PATH = REPO_ROOT / ".env"
# サーバー時刻と UTC のずれで取りこぼさないための余白
RANGE_PADDING = timedelta(days=2)
FALLBACK_BAR_COUNTS = (100000, 50000, 20000, 10000, 5000)


def load_env(path=ENV_PATH) -> None:
    """.env の KEY=VALUE を環境変数へ（既存の値は上書きしない）。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def connect():
    """MT5 に接続して mt5 モジュールを返す。MT5_* が未設定なら起動中ターミナルのログイン済み口座を使う。"""
    import MetaTrader5 as mt5

    load_env()
    kwargs = {}
    if os.environ.get("MT5_LOGIN"):
        kwargs = {
            "login": int(os.environ["MT5_LOGIN"]),
            "password": os.environ.get("MT5_PASSWORD", ""),
            "server": os.environ.get("MT5_SERVER", ""),
        }
    if not mt5.initialize(**kwargs):
        raise RuntimeError(f"MT5 接続失敗: {mt5.last_error()}")
    return mt5


def fetch_rates(
    mt5,
    symbol: str,
    timeframe: str,
    timeframe_hours: float,
    start_utc: datetime,
    server_timezone: str,
) -> pd.DataFrame:
    """start_utc 以降の確定済み bar を取得。time は UTC。形成中の最新 bar は除外する。"""
    if not mt5.symbol_select(symbol, True):
        raise RuntimeError(f"symbol を選択できない: {symbol} {mt5.last_error()}")

    now_utc = datetime.now(timezone.utc)
    tf_const = getattr(mt5, f"TIMEFRAME_{timeframe}")
    rates = mt5.copy_rates_range(symbol, tf_const, start_utc - RANGE_PADDING, now_utc + RANGE_PADDING)
    if rates is None or len(rates) == 0:
        # 期間が長すぎると None が返ることがある（M15 の 10 年分など）。取得できる最大本数まで減らして再試行する
        for count in FALLBACK_BAR_COUNTS:
            rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, count)
            if rates is not None and len(rates) > 0:
                break
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"bar を取得できない: {symbol} {timeframe} {mt5.last_error()}")

    df = pd.DataFrame(rates)
    df["time"] = server_time_to_utc(df["time"], server_timezone)
    closed = df["time"] + pd.Timedelta(hours=timeframe_hours) <= pd.Timestamp(now_utc)
    return df[closed].reset_index(drop=True)


def fetch_symbol_info(mt5, symbol: str) -> dict:
    """契約仕様とスワップ。Backtester がコスト計算に使う。"""
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError(f"symbol_info を取得できない: {symbol} {mt5.last_error()}")
    out = info._asdict()
    out["fetched_at_utc"] = datetime.now(timezone.utc).isoformat()
    return out
