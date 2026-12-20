import tempfile
import unittest
from pathlib import Path

import pandas as pd

from tools.data import store
from tools.data.config import load_market_config
from tools.data.timeutil import server_time_to_utc
from tools.data.validate import validate_bars

CFG = load_market_config()
H4 = CFG["timeframe_hours"]["H4"]


def make_bars(start: str, periods: int, freq: str = "4h") -> pd.DataFrame:
    times = pd.date_range(start, periods=periods, freq=freq, tz="UTC")
    return pd.DataFrame(
        {
            "time": times,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "spread": 20,
        }
    )


class ValidateTest(unittest.TestCase):
    def test_clean_data_ok(self):
        # 2024-01-01 は月曜
        rep = validate_bars(make_bars("2024-01-01", 30), H4, CFG)
        self.assertTrue(rep.ok)
        self.assertEqual(rep.warnings, [])

    def test_duplicate_time_is_error(self):
        df = make_bars("2024-01-01", 10)
        df = pd.concat([df, df.iloc[[3]]]).sort_values("time").reset_index(drop=True)
        rep = validate_bars(df, H4, CFG)
        self.assertFalse(rep.ok)

    def test_bad_ohlc_is_error(self):
        df = make_bars("2024-01-01", 10)
        df.loc[2, "high"] = 50.0
        self.assertFalse(validate_bars(df, H4, CFG).ok)

    def test_midweek_gap_is_warning(self):
        df = make_bars("2024-01-01", 30)
        df = df.drop(index=range(5, 10)).reset_index(drop=True)  # 月曜の 20 時間欠損
        rep = validate_bars(df, H4, CFG)
        self.assertTrue(rep.ok)
        self.assertTrue(any("欠損" in w for w in rep.warnings))

    def test_weekend_gap_not_flagged(self):
        fri = make_bars("2024-01-05 00:00", 6)  # 金曜
        mon = make_bars("2024-01-08 00:00", 6)  # 翌月曜
        rep = validate_bars(pd.concat([fri, mon]).reset_index(drop=True), H4, CFG)
        self.assertEqual(rep.warnings, [])

    def test_spread_outlier_is_warning(self):
        df = make_bars("2024-01-01", 30)
        df.loc[4, "spread"] = 20 * CFG["validation"]["spread_outlier_multiple"] + 1
        rep = validate_bars(df, H4, CFG)
        self.assertTrue(any("spread" in w for w in rep.warnings))


class TimeTest(unittest.TestCase):
    def test_server_time_converted_to_utc(self):
        # サーバー時刻 2024-01-15 00:00 (冬時間 UTC+2) → UTC 2024-01-14 22:00
        epoch = pd.Series([int((pd.Timestamp("2024-01-15 00:00") - pd.Timestamp("1970-01-01")).total_seconds())])
        utc = server_time_to_utc(epoch, "Europe/Athens")
        self.assertEqual(utc.iloc[0], pd.Timestamp("2024-01-14 22:00", tz="UTC"))

    def test_empty_timezone_rejected(self):
        with self.assertRaises(ValueError):
            server_time_to_utc(pd.Series([0]), "")


class StoreTest(unittest.TestCase):
    def test_merge_prefers_new_and_roundtrips(self):
        old = make_bars("2024-01-01", 5)
        new = make_bars("2024-01-01 12:00", 5)
        new["close"] = 105.0
        merged = store.merge_bars(old, new)
        self.assertTrue(merged["time"].is_unique)
        self.assertEqual(len(merged), 8)
        self.assertEqual(merged.loc[merged["time"] == new["time"].iloc[0], "close"].iloc[0], 105.0)

        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            store.write_bars(base, "XAUUSD", "H4", merged)
            loaded = store.load_bars(base, "XAUUSD", "H4")
            pd.testing.assert_frame_equal(loaded, merged)
            self.assertEqual(store.last_bar_time(base, "XAUUSD", "H4"), merged["time"].iloc[-1])


if __name__ == "__main__":
    unittest.main()
