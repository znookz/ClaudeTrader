import unittest

import numpy as np
import pandas as pd

from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy
from tools.strategy.winrate import daily_bars, ny_clock

HOURS = {"M15": 0.25, "H1": 1.0}


def fx_times(freq: str, weeks: int) -> pd.DatetimeIndex:
    """เวลาเปิดแท่งของตลาด FX: อาทิตย์ 17:00 ถึงศุกร์ 17:00 นิวยอร์ก"""
    t = pd.date_range("2021-01-03 22:00", periods=int(weeks * 7 * 24 / HOURS[freq]), freq={"M15": "15min", "H1": "h"}[freq], tz="UTC")
    ny = t.tz_convert("America/New_York")
    minute = ny.hour * 60 + ny.minute
    closed = (ny.day_of_week == 5) | ((ny.day_of_week == 4) & (minute >= 1020)) | ((ny.day_of_week == 6) & (minute < 1020))
    return t[~closed]


def walk(freq: str, weeks: int, seed: int = 1) -> pd.DataFrame:
    t, rng = fx_times(freq, weeks), np.random.default_rng(seed)
    close = 1 + np.cumsum(rng.normal(0, 0.0005, len(t)))
    open_ = np.concatenate([[1.0], close[:-1]])
    # กระโดดช่วงเปิดสัปดาห์ เพื่อให้มี gap
    jump = np.concatenate([[False], np.asarray(t[1:] - t[:-1] > pd.Timedelta(hours=36))])
    shift = np.cumsum(np.where(jump, rng.choice([-0.01, 0.01], len(t)), 0))
    close, open_ = close + shift, open_ + shift
    wick = rng.random(len(t)) * 0.0003
    return pd.DataFrame({"time": t, "open": open_, "high": np.maximum(open_, close) + wick, "low": np.minimum(open_, close) - wick, "close": close, "spread": 10.0})


def params(name: str) -> dict:
    return {**load_params(name), "point": 0.00001, "session": {"tz": "America/New_York", "open": "09:30", "close": "16:00"}}


class WinrateStrategies(unittest.TestCase):
    CASES = {"night_revert": ("M15", 12), "index_dip": ("H1", 80), "cross_daily_revert": ("H1", 40), "gold_dip": ("H1", 80), "weekend_gap": ("M15", 14),
             "index_ibs": ("H1", 80), "index_gap_fade": ("M15", 14), "gold_night_revert": ("M15", 12)}

    def signals(self, name):
        freq, weeks = self.CASES[name]
        bars, p = walk(freq, weeks, seed=2), params(name)
        return bars, p, load_strategy(name).generate_signals(bars, bars, p)

    def test_contract_and_no_lookahead(self):
        for name, (freq, _) in self.CASES.items():
            with self.subTest(name):
                bars, p, sig = self.signals(name)
                self.assertEqual(validate_signals(sig, bars), [])
                self.assertGreater(int((sig["enter_long"] | sig["enter_short"]).sum()), 3)
                self.assertEqual(check_no_lookahead(load_strategy(name).generate_signals, bars, bars, p, HOURS[freq], HOURS[freq]), [])

    def test_trading_day_starts_at_17_new_york_in_both_seasons(self):
        t = pd.Series(pd.to_datetime(["2021-01-10 22:00", "2021-01-11 21:59", "2021-07-11 21:00", "2021-07-12 20:59"], utc=True))
        offset, day = ny_clock(t)
        self.assertEqual(offset.tolist(), [0, 1439, 0, 1439])
        self.assertEqual(day.dt.strftime("%m-%d").tolist(), ["01-11", "01-11", "07-12", "07-12"])

    def test_no_sunday_daily_bar(self):
        bars = walk("H1", 6)
        _, day = ny_clock(bars["time"])
        self.assertEqual(set(daily_bars(bars, day).index.day_of_week), {0, 1, 2, 3, 4})

    def test_entries_avoid_rollover_and_only_fill_in_window(self):
        for name in self.CASES:
            bars, p, sig = self.signals(name)
            fill = bars["time"].shift(-1)[sig["enter_long"] | sig["enter_short"]].dropna()
            offset, _ = ny_clock(fill)
            self.assertGreaterEqual(offset.min(), 120, name)
            if name.endswith("night_revert"):
                self.assertLessEqual(offset.max(), 480)

    def test_dip_uses_last_closed_day(self):
        bars, p, sig = self.signals("cross_daily_revert")
        _, day = ny_clock(bars["time"])
        row = int(np.flatnonzero(sig["enter_long"])[0])
        changed = bars.copy()
        changed.loc[day == day[row], ["open", "high", "low", "close"]] += 0.5  # เปลี่ยนวันปัจจุบัน ต้องไม่กระทบการตัดสินใจของวันนั้น
        again = load_strategy("cross_daily_revert").generate_signals(changed, changed, p)
        self.assertTrue(again["enter_long"][row])
        self.assertEqual(again["stop_distance"][row], sig["stop_distance"][row])

    def test_gap_trades_toward_friday_close(self):
        bars, p, sig = self.signals("weekend_gap")
        for row in np.flatnonzero(sig["enter_long"] | sig["enter_short"]):
            before = bars["time"][:row + 1].diff() > pd.Timedelta(hours=36)
            friday = bars["close"][np.flatnonzero(before)[-1] - 1]
            side = 1 if sig["enter_long"][row] else -1
            self.assertAlmostEqual(bars["close"][row] + side * sig["take_profit_distance"][row], friday, places=9)

    def test_index_gap_uses_last_cash_close_and_fills_at_the_open(self):
        bars, p, sig = self.signals("index_gap_fade")
        ny = bars["time"].dt.tz_convert("America/New_York")
        minute = ny.dt.hour * 60 + ny.dt.minute
        rows = np.flatnonzero(sig["enter_long"] | sig["enter_short"])
        self.assertGreater(len(rows), 3)
        for row in rows:
            self.assertEqual(minute[row + 1], 9 * 60 + 30)
            cash = bars["close"][:row + 1][minute[:row + 1] == 15 * 60 + 45].iloc[-1]
            side = 1 if sig["enter_long"][row] else -1
            self.assertAlmostEqual(bars["close"][row] + side * sig["take_profit_distance"][row], cash, places=9)


if __name__ == "__main__":
    unittest.main()
