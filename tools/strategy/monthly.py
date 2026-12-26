"""กลยุทธ์รอบ 3 (trial 58-63): แนวตามเทรนด์ breakout และช่วงเวลา · กติกาอยู่ใน strategies/<name>/spec.md
คอลัมน์ eligible / stop_ref ใช้เทียบกับการเข้าแบบสุ่ม ความหมายเดียวกับใน winrate.py"""
import numpy as np
import pandas as pd

from tools.analysis.indicators import atr

from .session import parse_hhmm
from .winrate import DAY_MINUTES, DECISION_NY, NEW_YORK, _bar_minutes, _decision_rows, _frame, daily_bars, ny_clock, previous_day, since_rollover

HALF_HOUR = 30


def _daily(bars: pd.DataFrame, atr_period: int) -> tuple[pd.Series, pd.Series, pd.DataFrame, pd.Series]:
    """(นาทีนับจาก rollover, วันซื้อขาย, แท่งวัน, ATR รายวันที่พ้นช่วง warm-up แล้ว)"""
    offset, day = ny_clock(bars["time"])
    d = daily_bars(bars, day)
    rng = atr(d, atr_period)
    rng.iloc[:atr_period] = np.nan
    return offset, day, d, rng


def btc_trend(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    offset, day, d, rng = _daily(bars, p["atr_period"])
    prev = lambda s: previous_day(s.astype(float), day)
    # ระดับ breakout ไม่รวมวันที่ใช้ตัดสินใจ
    top, bottom = d["high"].rolling(p["entry_days"]).max().shift(1), d["low"].rolling(p["entry_days"]).min().shift(1)
    exit_top, exit_bottom = d["high"].rolling(p["exit_days"]).max().shift(1), d["low"].rolling(p["exit_days"]).min().shift(1)
    decide = _decision_rows(offset, day, _bar_minutes(p)) & np.isfinite(prev(rng)) & np.isfinite(prev(top))
    close = prev(d["close"])
    return _frame(
        bars, enter_long=decide & (close > prev(top)), enter_short=decide & (close < prev(bottom)),
        exit_long=decide & (close < prev(exit_bottom)), exit_short=decide & (close > prev(exit_top)),
        stop_ref=p["stop_atr"] * prev(rng), eligible=decide,
        entry_reason=f"ปิดรายวันทะลุกรอบ {p['entry_days']} วัน ปิดที่ " + pd.Series(close).round(2).astype(str),
    )


def trend_multi(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    offset, day, d, rng = _daily(bars, p["atr_period"])
    prev = lambda s: previous_day(s.astype(float), day)
    decide = _decision_rows(offset, day, _bar_minutes(p)) & np.isfinite(prev(rng))
    past = prev(d["close"] / d["close"].shift(p["lookback_days"]) - 1)
    month = day.dt.year * 12 + day.dt.month
    order = decide.astype(int).groupby(month).cumsum()
    first_of_month = decide & (order == 1)
    # ทิศทางถูกกำหนดวันแรกของเดือน · เข้าได้ 2 วันแรก เพราะตอนกลับทิศต้องปิดไม้เก่าก่อนหนึ่งวัน
    side = pd.Series(np.sign(past), index=bars.index).where(first_of_month).groupby(month).ffill()
    enter = decide & (order <= 2)
    return _frame(
        bars, enter_long=enter & (side > 0), enter_short=enter & (side < 0),
        exit_long=first_of_month & (side < 0), exit_short=first_of_month & (side > 0),
        stop_ref=p["stop_atr"] * prev(rng), eligible=decide & np.isfinite(past),
        entry_reason=f"ผลตอบแทน {p['lookback_days']} วันที่ผ่านมา = " + pd.Series(past * 100).round(1).astype(str) + "%",
    )


def index_noise_breakout(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    """กรอบ noise ของแต่ละเวลา = ระยะเฉลี่ยจากราคาเปิดตลาดหุ้น ณ เวลาเดียวกันของ N วันก่อน"""
    minutes, close = _bar_minutes(p), bars["close"]
    ny = bars["time"].dt.tz_convert(NEW_YORK)
    start = ny.dt.hour * 60 + ny.dt.minute
    ends = start + minutes
    cash_open, cash_close = parse_hhmm(p["cash_open_ny"]), parse_hhmm(p["cash_close_ny"])
    date = ny.dt.tz_localize(None).dt.normalize()
    in_cash = (start >= cash_open) & (ends <= cash_close) & (ny.dt.day_of_week < 5)
    opened = bars["open"].where(start == cash_open).groupby(date).ffill()
    last_cash = close.where(in_cash)
    # ราคาปิดตลาดหุ้นของวันก่อนหน้า
    prev_close = last_cash.groupby(date).last().dropna().shift(1).reindex(date).to_numpy()
    move = (close / opened - 1).abs().where(in_cash)
    noise = move[in_cash].groupby(ends[in_cash]).transform(lambda s: s.shift(1).rolling(p["noise_days"]).mean()).reindex(bars.index)
    upper = np.maximum(opened, prev_close) * (1 + p["band_mult"] * noise)
    lower = np.minimum(opened, prev_close) * (1 - p["band_mult"] * noise)
    _, day, _, rng = _daily(bars, p["atr_period"])
    day_range = previous_day(rng, day)
    check = in_cash & (ends % HALF_HOUR == 0) & upper.notna() & np.isfinite(day_range)
    can_enter = check & (ends >= parse_hhmm(p["first_entry_ny"])) & (ends <= parse_hhmm(p["last_entry_ny"]))
    out = ~in_cash | (ends >= parse_hhmm(p["flat_ny"]))
    return _frame(
        bars, enter_long=can_enter & (close > upper), enter_short=can_enter & (close < lower),
        exit_long=out | (check & (close <= upper)), exit_short=out | (check & (close >= lower)),
        stop_ref=p["stop_atr"] * day_range, eligible=can_enter,
        entry_reason="หลุดกรอบ noise ระหว่างวัน กรอบบน " + upper.round(1).astype(str) + " กรอบล่าง " + lower.round(1).astype(str),
    )


def london_break(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    offset, day = ny_clock(bars["time"])
    ends = offset + _bar_minutes(p)
    at = lambda key: since_rollover(parse_hhmm(p[key]))
    asia = (offset >= at("asia_start_ny")) & (ends <= at("asia_end_ny"))
    after = ends > at("asia_end_ny")
    top = bars["high"].where(asia).groupby(day).cummax().groupby(day).ffill().where(after)
    bottom = bars["low"].where(asia).groupby(day).cummin().groupby(day).ffill().where(after)
    window = after & (ends <= at("last_entry_ny")) & (top > bottom)
    close = bars["close"]
    broke = window & ((close > top) | (close < bottom))
    first = broke & (broke.groupby(day).cumsum() == 1)
    outside = (ends >= at("flat_ny")) | (ends <= at("asia_end_ny"))
    return _frame(
        bars, enter_long=first & (close > top), enter_short=first & (close < bottom), exit_long=outside, exit_short=outside,
        stop_ref=p["stop_range"] * (top - bottom), eligible=window,
        entry_reason="ทะลุกรอบช่วงเอเชีย " + bottom.round(5).astype(str) + " - " + top.round(5).astype(str),
    )


def gold_night(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    offset, day, _, rng = _daily(bars, p["atr_period"])
    minutes, day_range = _bar_minutes(p), previous_day(rng, day)
    decide = _decision_rows(offset, day, minutes) & np.isfinite(day_range)
    start, end = since_rollover(parse_hhmm(DECISION_NY)), since_rollover(parse_hhmm(p["exit_ny"]))
    closes_at = (offset + minutes) % DAY_MINUTES
    outside = (closes_at >= end) | (closes_at < start)
    # เทียบกับการซื้อช่วงอื่นที่ถือเท่ากันและจบก่อนช่วงสเปรดกว้าง
    latest = DAY_MINUTES - 15 - (end - start)
    return _frame(
        bars, enter_long=decide, enter_short=False, exit_long=outside, exit_short=outside, stop_ref=p["stop_atr"] * day_range,
        eligible=(closes_at >= start) & (closes_at <= latest) & np.isfinite(day_range), entry_reason="ซื้อทองช่วงเอเชีย ปิดก่อนลอนดอนเปิด",
    )


def turn_of_month(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    offset, day, _, rng = _daily(bars, p["atr_period"])
    day_range = previous_day(rng, day)
    decide = _decision_rows(offset, day, _bar_minutes(p)) & np.isfinite(day_range)
    dates = day.to_numpy().astype("datetime64[D]")
    month = dates.astype("datetime64[M]")
    # นับวันทำการจันทร์-ศุกร์จากปฏิทิน รู้ล่วงหน้าได้ (ไม่หักวันหยุดตลาด)
    number = np.busday_count(month.astype("datetime64[D]"), dates) + 1
    left = np.busday_count(dates, (month + np.timedelta64(1, "M")).astype("datetime64[D]"))
    entry = decide & (left == p["days_before"])
    leave = decide & (number > p["days_after"]) & (left > p["days_before"])
    return _frame(
        bars, enter_long=entry, enter_short=False, exit_long=leave, exit_short=leave, stop_ref=p["stop_atr"] * day_range, eligible=decide,
        entry_reason=f"เหลือ {p['days_before']} วันทำการสุดท้ายของเดือน",
    )
