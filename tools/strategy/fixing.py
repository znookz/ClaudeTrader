"""กลยุทธ์รอบ 4 (trial 65-66): แรงซื้อขายดอลลาร์รอบเวลา fixing · กติกาอยู่ใน strategies/<name>/spec.md
เวลาของแต่ละขาเป็นเวลาท้องถิ่น จึงเลื่อนตาม DST ของแต่ละเมืองเอง"""
import numpy as np
import pandas as pd

from .session import parse_hhmm
from .monthly import _daily
from .winrate import DAY_MINUTES, _bar_minutes, _frame, previous_day, since_rollover

TOKYO = "Asia/Tokyo"
FRIDAY = 4


def _local_close(bars: pd.DataFrame, minutes: int, tz: str) -> pd.Series:
    """เวลาท้องถิ่นตอนแท่งปิด"""
    return (bars["time"] + pd.Timedelta(minutes=minutes)).dt.tz_convert(tz)


def _minute(local: pd.Series) -> pd.Series:
    return local.dt.hour * 60 + local.dt.minute


def fix_reversal(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    """p["legs"][symbol] = [{side, start, start_tz, end_ny}] · ทุกขาจบก่อน rollover และเริ่มหลัง 19:00 นิวยอร์ก"""
    minutes = _bar_minutes(p)
    offset, day, _, rng = _daily(bars, p["atr_period"])
    ends, day_range = offset + minutes, previous_day(rng, day)
    ready = pd.Series(np.isfinite(day_range), index=bars.index)
    never = pd.Series(False, index=bars.index)  # คู่เงินที่มีขาเดียวต้องได้ False ทั้งคอลัมน์ของอีกฝั่ง
    enter, hold = {1: never, -1: never}, {1: never, -1: never}
    for leg in p["legs"][p["symbol"]]:
        start = _minute(_local_close(bars, minutes, leg["start_tz"])) == (parse_hhmm(leg["start"]) + p["start_shift_min"]) % DAY_MINUTES
        inside = start.groupby(day).cummax() & (ends < since_rollover(parse_hhmm(leg["end_ny"])) + p["end_shift_min"])
        enter[leg["side"]] = enter[leg["side"]] | (start & inside & ready)
        hold[leg["side"]] = hold[leg["side"]] | inside
    clear = since_rollover(parse_hhmm(p["random_from_ny"])), since_rollover(parse_hhmm(p["random_to_ny"]))
    return _frame(
        bars, enter_long=enter[1], enter_short=enter[-1], exit_long=~hold[1], exit_short=~hold[-1], stop_ref=p["stop_atr"] * day_range,
        eligible=(ends >= clear[0]) & (ends <= clear[1]) & ready, entry_reason="ช่วงเวลารอบ fixing (ดอลลาร์แข็งก่อน อ่อนหลัง)",
    )


def is_gotobi(date: pd.Series, days: list[int]) -> pd.Series:
    """วันที่ 5 10 15 20 25 30 · ถ้าตรงเสาร์อาทิตย์เลื่อนมาวันศุกร์ก่อนหน้า (ไม่รู้วันหยุดญี่ปุ่น)"""
    hit = date.dt.day.isin(days)
    for ahead in (1, 2):
        hit = hit | ((date.dt.day_of_week == FRIDAY) & (date + pd.Timedelta(days=ahead)).dt.day.isin(days))
    return hit & (date.dt.day_of_week <= FRIDAY)


def gotobi(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    minutes = _bar_minutes(p)
    _, day, _, rng = _daily(bars, p["atr_period"])
    day_range = previous_day(rng, day)
    local = _local_close(bars, minutes, TOKYO)
    minute, date = _minute(local), local.dt.tz_localize(None).dt.normalize()
    start, end = parse_hhmm(p["start_jst"]) + p["start_shift_min"], parse_hhmm(p["end_jst"]) + p["end_shift_min"]
    # วันจันทร์ 03:00 โตเกียวตลาดยังปิด จึงเหลืออังคารถึงศุกร์
    decide = (minute == start) & date.dt.day_of_week.between(1, FRIDAY) & np.isfinite(day_range)
    outside = (minute >= end) | (minute < start)
    return _frame(
        bars, enter_long=decide & is_gotobi(date, p["gotobi_days"]), enter_short=False, exit_long=outside, exit_short=outside,
        stop_ref=p["stop_atr"] * day_range, eligible=decide, entry_reason="วันชำระเงินของบริษัทญี่ปุ่น ซื้อดอลลาร์ก่อน fixing 9:55 โตเกียว",
    )
