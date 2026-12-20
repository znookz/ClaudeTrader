import os
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tools.news import fred
from tools.news.config import load_events_config
from tools.news.event_calendar import Event, assess_event_risk, event_time_utc
from tools.news.macro import aggregate, score_series, stale_warnings

CFG = load_events_config()
TZ = CFG["calendar"]["timezone"]
SPEC_REAL_YIELD = next(s for s in CFG["macro"]["series"] if s["id"] == "DFII10")
SPEC_USD = next(s for s in CFG["macro"]["series"] if s["id"] == "DTWEXBGS")


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


class EventTimeTest(unittest.TestCase):
    def test_winter_time(self):
        # 冬時間 (UTC-5): 08:30 ET = 13:30 UTC
        self.assertEqual(event_time_utc(date(2024, 3, 8), "08:30", TZ), utc(2024, 3, 8, 13, 30))

    def test_summer_time(self):
        # 夏時間 (UTC-4): 08:30 ET = 12:30 UTC
        self.assertEqual(event_time_utc(date(2024, 7, 11), "08:30", TZ), utc(2024, 7, 11, 12, 30))


class EventRiskTest(unittest.TestCase):
    def setUp(self):
        self.cpi = Event("CPI", "high", utc(2024, 7, 11, 12, 30))
        self.gdp = Event("GDP", "medium", utc(2024, 7, 25, 12, 30))

    def test_inside_blackout_blocks(self):
        now = self.cpi.time_utc - timedelta(hours=CFG["calendar"]["blackout_before_hours"] - 1)
        self.assertEqual(assess_event_risk([self.cpi], now, CFG)["event_risk"], "block")

    def test_after_window_not_blocking(self):
        now = self.cpi.time_utc + timedelta(hours=CFG["calendar"]["blackout_after_hours"] + 1)
        self.assertNotEqual(assess_event_risk([self.cpi], now, CFG)["event_risk"], "block")

    def test_day_before_is_caution(self):
        now = self.cpi.time_utc - timedelta(days=1)
        self.assertEqual(assess_event_risk([self.cpi], now, CFG)["event_risk"], "caution")

    def test_far_event_is_clear(self):
        now = self.cpi.time_utc - timedelta(days=CFG["calendar"]["caution_days"] + 5)
        self.assertEqual(assess_event_risk([self.cpi], now, CFG)["event_risk"], "clear")

    def test_medium_event_never_blocks(self):
        now = self.gdp.time_utc
        self.assertEqual(assess_event_risk([self.gdp], now, CFG)["event_risk"], "caution")


def series(values_by_day: list[tuple[int, float]]) -> list[tuple[date, float]]:
    base = date(2024, 1, 1)
    return [(base + timedelta(days=d), v) for d, v in values_by_day]


class MacroTest(unittest.TestCase):
    LOOKBACK = CFG["macro"]["lookback_days"]

    def test_falling_real_yield_is_bullish(self):
        c = score_series(series([(0, 2.0), (self.LOOKBACK, 1.7)]), SPEC_REAL_YIELD, self.LOOKBACK)
        self.assertEqual(c["gold_signal"], 1)

    def test_small_move_is_neutral(self):
        c = score_series(series([(0, 2.0), (self.LOOKBACK, 2.01)]), SPEC_REAL_YIELD, self.LOOKBACK)
        self.assertEqual(c["gold_signal"], 0)

    def test_rising_dollar_is_bearish(self):
        c = score_series(series([(0, 100.0), (self.LOOKBACK, 102.0)]), SPEC_USD, self.LOOKBACK)
        self.assertEqual(c["gold_signal"], -1)

    def test_not_enough_history_raises(self):
        with self.assertRaises(ValueError):
            score_series(series([(0, 2.0), (5, 1.7)]), SPEC_REAL_YIELD, self.LOOKBACK)

    def test_aggregate_weighted(self):
        comps = [
            {"gold_signal": 1, "weight": 2},
            {"gold_signal": -1, "weight": 1},
            {"gold_signal": 0, "weight": 1},
        ]
        r = aggregate(comps, CFG["macro"])
        self.assertAlmostEqual(r["score"], 0.25)
        self.assertEqual(r["macro_bias"], "neutral")  # 閾値ちょうどは中立

    def test_stale_series_warned(self):
        comps = [{"series": "X", "last_date": "2024-01-01"}]
        self.assertEqual(len(stale_warnings(comps, date(2024, 2, 1), CFG["macro"]["max_staleness_days"])), 1)


class FredTest(unittest.TestCase):
    def test_resolve_exact_name(self):
        releases = {"releases": [{"id": 10, "name": "Consumer Price Index"}]}
        with mock.patch.object(fred, "get_json", return_value=releases):
            self.assertEqual(fred.resolve_release_ids(CFG, ["Consumer Price Index"]), {"Consumer Price Index": 10})

    def test_resolve_missing_name_lists_candidates(self):
        releases = {"releases": [{"id": 10, "name": "Consumer Price Index"}]}
        with mock.patch.object(fred, "get_json", return_value=releases):
            with self.assertRaises(KeyError) as ctx:
                fred.resolve_release_ids(CFG, ["Consumer Price Indx"])
        self.assertIn("Consumer Price Index", str(ctx.exception))

    def test_missing_values_dropped(self):
        data = {"observations": [{"date": "2024-01-01", "value": "."}, {"date": "2024-01-02", "value": "1.5"}]}
        with mock.patch.object(fred, "get_json", return_value=data):
            self.assertEqual(fred.series_observations(CFG, "DFII10", date(2024, 1, 1)), [(date(2024, 1, 2), 1.5)])

    def test_error_message_does_not_leak_api_key(self):
        secret = "SECRETKEY123"
        err = urllib.error.HTTPError(f"https://x/?api_key={secret}", 400, "Bad", {}, None)
        with mock.patch.dict(os.environ, {CFG["fred"]["api_key_env"]: secret}):
            with mock.patch("urllib.request.urlopen", side_effect=err):
                with self.assertRaises(RuntimeError) as ctx:
                    fred.get_json(CFG, "releases", {})
        self.assertNotIn(secret, str(ctx.exception))

    def test_missing_key_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(fred, "load_env"):
                with self.assertRaises(RuntimeError):
                    fred.api_key(CFG)


if __name__ == "__main__":
    unittest.main()
