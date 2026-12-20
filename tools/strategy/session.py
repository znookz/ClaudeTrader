"""day trading 用の時刻ユーティリティ（時刻はすべて UTC）。"""
import pandas as pd

MINUTES_PER_HOUR = 60


def parse_hhmm(text: str) -> int:
    """"07:00" -> 0 時からの分。"""
    hour, minute = (int(x) for x in text.split(":"))
    return hour * MINUTES_PER_HOUR + minute


def minutes_of_day(times: pd.Series) -> pd.Series:
    return times.dt.hour * MINUTES_PER_HOUR + times.dt.minute
