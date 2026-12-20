import pandas as pd


def server_time_to_utc(epoch_seconds: pd.Series, server_timezone: str) -> pd.Series:
    """MT5 の time はサーバー時刻を UTC とみなした epoch で返る。
    サーバーのタイムゾーンとして解釈し直して UTC に変換する。"""
    if not server_timezone:
        raise ValueError("config/market.toml の broker.server_timezone が未設定")
    naive = pd.to_datetime(epoch_seconds, unit="s")
    local = naive.dt.tz_localize(
        server_timezone, ambiguous="infer", nonexistent="shift_forward"
    )
    return local.dt.tz_convert("UTC")
