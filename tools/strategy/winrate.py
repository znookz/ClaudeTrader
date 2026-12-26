"""กลยุทธ์แนว mean reversion ที่ตั้งใจให้ win rate สูง (trial 48-52) · กติกาอยู่ใน strategies/<name>/spec.md
วันซื้อขายนับจาก 17:00 นิวยอร์ก (เวลา rollover) เพื่อไม่ให้มีแท่งวันอาทิตย์สั้นๆ ปนใน RSI/ATR

คอลัมน์เสริมสำหรับการเทียบกับการเข้าแบบสุ่ม (engine ไม่ใช้):
- eligible: แท่งที่กติกาอนุญาตให้เข้าได้ ก่อนดูเงื่อนไขราคา
- stop_ref: ระยะ stop ตามสูตรของกลยุทธ์ที่แท่งนั้น"""
import numpy as np
import pandas as pd

from tools.analysis.indicators import atr, rsi

from .session import parse_hhmm

NEW_YORK = "America/New_York"
DAY_MINUTES = 1440
DAY_START_NY = 17 * 60
NEW_WEEK_GAP = pd.Timedelta(hours=36)
DECISION_NY = "19:00"  # พ้นช่วงสเปรดกว้างหลัง rollover แล้ว


def since_rollover(ny_minute):
    """นาทีนับจาก 17:00 นิวยอร์ก (0-1439)"""
    return (ny_minute - DAY_START_NY) % DAY_MINUTES


def ny_clock(times: pd.Series) -> tuple[pd.Series, pd.Series]:
    """(นาทีนับจาก rollover, วันซื้อขาย) ของเวลาเปิดแท่ง"""
    ny = times.dt.tz_convert(NEW_YORK)
    day = (ny.dt.tz_localize(None) + pd.Timedelta(minutes=DAY_MINUTES - DAY_START_NY)).dt.normalize()
    return since_rollover(ny.dt.hour * 60 + ny.dt.minute), day


def daily_bars(bars: pd.DataFrame, day: pd.Series) -> pd.DataFrame:
    g = bars.groupby(day.to_numpy())
    return pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(), "close": g["close"].last()})


def previous_day(values: pd.Series, day: pd.Series) -> np.ndarray:
    """ค่าของวันที่ปิดแล้วล่าสุดก่อนวันของแต่ละแท่ง"""
    return values.shift(1).reindex(day.to_numpy()).to_numpy()


def _frame(bars: pd.DataFrame, **columns) -> pd.DataFrame:
    out = pd.DataFrame({"time": bars["time"].to_numpy()})
    out["time"] = bars["time"].reset_index(drop=True)
    for name, value in columns.items():
        out[name] = value
    entry = out["enter_long"] | out["enter_short"]
    out["stop_distance"] = out["stop_ref"].where(entry)
    out["entry_reason"] = out["entry_reason"].where(entry, "")
    return out


def _bar_minutes(p: dict) -> int:
    return round(p["timeframe_hours"][p["timeframes"]["signal"]] * 60)


def night_revert(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    close = bars["close"]
    offset, _ = ny_clock(bars["time"])
    closes_at = (offset + _bar_minutes(p)) % DAY_MINUTES
    start, last, flat = (since_rollover(parse_hhmm(p[k])) for k in ("entry_start_ny", "entry_end_ny", "flat_ny"))
    mean = close.rolling(p["bb_period"]).mean()
    width = p["bb_width"] * close.rolling(p["bb_period"]).std(ddof=0)
    stop = p["stop_atr"] * atr(bars, p["atr_period"])
    window = (closes_at >= start) & (closes_at <= last) & mean.notna()
    room = (mean - close).abs() >= p["min_target_spreads"] * bars["spread"] * p["point"]
    outside = (closes_at >= flat) | (closes_at < start)
    return _frame(
        bars, enter_long=window & room & (close < mean - width), enter_short=window & room & (close > mean + width),
        exit_long=(close >= mean) | outside, exit_short=(close <= mean) | outside, stop_ref=stop, eligible=window,
        entry_reason=f"M15 ปิดนอก Bollinger({p['bb_period']}, {p['bb_width']}) ช่วงกลางคืน เล่นกลับเข้าค่าเฉลี่ย " + mean.round(5).astype(str),
    )


def _decision_rows(offset: pd.Series, day: pd.Series, bar_minutes: int) -> pd.Series:
    """แท่งแรกของแต่ละวันที่ปิดตั้งแต่ 19:00 นิวยอร์กเป็นต้นไป"""
    late = offset + bar_minutes >= since_rollover(parse_hhmm(DECISION_NY))
    return late & ~day.where(late).duplicated()


def daily_dip(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    offset, day = ny_clock(bars["time"])
    d = daily_bars(bars, day)
    strength, fast = rsi(d["close"], p["rsi_period"]), d["close"].rolling(p["exit_sma"]).mean()
    rng = atr(d, p["atr_period"])
    rng.iloc[:p["atr_period"]] = np.nan
    trend = d["close"] > d["close"].rolling(p["trend_sma"]).mean() if p["trend_sma"] else pd.Series(True, index=d.index)
    prev = lambda s: previous_day(s.astype(float), day)
    decide = _decision_rows(offset, day, _bar_minutes(p)) & np.isfinite(prev(rng))
    value, above = prev(strength), prev(d["close"] - fast)
    allowed = decide & (prev(trend) == 1)
    return _frame(
        bars, enter_long=allowed & (value < p["rsi_low"]),
        enter_short=allowed & (value > 100 - p["rsi_low"]) & p["allow_short"],
        exit_long=decide & (above > 0), exit_short=decide & (above < 0), stop_ref=p["stop_atr"] * prev(rng), eligible=allowed,
        max_hold_bars=float(p["max_hold_bars"]),
        entry_reason=f"RSI({p['rsi_period']}) รายวัน = " + pd.Series(value).round(1).astype(str),
    )


def weekend_gap(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    close, minutes = bars["close"], _bar_minutes(p)
    offset, day = ny_clock(bars["time"])
    closes_at = (offset + minutes) % DAY_MINUTES
    d = daily_bars(bars, day)
    rng = atr(d, p["atr_period"])
    rng.iloc[:p["atr_period"]] = np.nan
    day_range = previous_day(rng, day)
    opens_week = bars["time"].diff() > NEW_WEEK_GAP
    friday = close.shift(1).where(opens_week).ffill()
    first_day = day == day.where(opens_week).ffill()
    decide = _decision_rows(offset, day, minutes) & np.isfinite(day_range)
    gap = close - friday
    big = decide & first_day & (gap.abs() >= p["min_gap_atr"] * day_range)
    out_of_time = (closes_at >= since_rollover(parse_hhmm(p["flat_ny"]))) | (closes_at < since_rollover(parse_hhmm(DECISION_NY)))
    return _frame(
        bars, enter_long=big & (gap < 0), enter_short=big & (gap > 0), exit_long=out_of_time, exit_short=out_of_time,
        stop_ref=p["stop_atr"] * day_range, eligible=decide, take_profit_distance=gap.abs().where(big),
        entry_reason="gap จากราคาปิดวันศุกร์ = " + gap.round(5).astype(str),
    )


def index_ibs(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    offset, day = ny_clock(bars["time"])
    d = daily_bars(bars, day)
    ibs = (d["close"] - d["low"]) / (d["high"] - d["low"]).replace(0, np.nan)
    rng = atr(d, p["atr_period"])
    rng.iloc[:p["atr_period"]] = np.nan
    trend = d["close"] > d["close"].rolling(p["trend_sma"]).mean()
    prev = lambda s: previous_day(s.astype(float), day)
    decide = _decision_rows(offset, day, _bar_minutes(p)) & np.isfinite(prev(rng))
    value = prev(ibs)
    allowed = decide & (prev(trend) == 1)
    return _frame(
        bars, enter_long=allowed & (value < p["ibs_low"]), enter_short=False, exit_long=decide & (value > p["ibs_high"]), exit_short=False,
        stop_ref=p["stop_atr"] * prev(rng), eligible=allowed, max_hold_bars=float(p["max_hold_bars"]),
        entry_reason="ปิดใกล้จุดต่ำสุดของวัน IBS = " + pd.Series(value).round(2).astype(str),
    )


def index_gap_fade(bars: pd.DataFrame, p: dict) -> pd.DataFrame:
    """p["session"] = {tz, open, close} ของตลาดหุ้นจริง (runner ใส่ให้ตาม symbol)"""
    close, session = bars["close"], p["session"]
    local = bars["time"].dt.tz_convert(session["tz"])
    closes_at = (local.dt.hour * 60 + local.dt.minute + _bar_minutes(p)) % DAY_MINUTES
    start, end = parse_hhmm(session["open"]), parse_hhmm(session["close"])
    last_cash = close.where((closes_at > start) & (closes_at <= end)).ffill()
    _, day = ny_clock(bars["time"])
    d = daily_bars(bars, day)
    rng = atr(d, p["atr_period"])
    rng.iloc[:p["atr_period"]] = np.nan
    day_range = previous_day(rng, day)
    decide = (closes_at == start) & (local.dt.day_of_week < 5) & np.isfinite(day_range) & last_cash.notna()
    gap = close - last_cash
    fits = decide & (gap.abs() >= p["min_gap_atr"] * day_range) & (gap.abs() <= p["max_gap_atr"] * day_range)
    outside = (closes_at >= end) | (closes_at < start)
    return _frame(
        bars, enter_long=fits & (gap < 0), enter_short=fits & (gap > 0), exit_long=outside, exit_short=outside,
        stop_ref=p["stop_atr"] * day_range, eligible=decide, take_profit_distance=gap.abs().where(fits),
        entry_reason="gap เปิดตลาดเทียบราคาปิดตลาดหุ้นวันก่อน = " + gap.round(2).astype(str),
    )
