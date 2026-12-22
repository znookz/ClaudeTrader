import unittest
from datetime import date

import pandas as pd

from tools.news.config import load_events_config
from tools.strategy.base import validate_signals
from tools.strategy.loader import load_params
from tools.strategy.macro_day import MacroScorer, available_dates, generate_macro_day_signals

PARAMS = load_params("macro_day")
MACRO = load_events_config()["macro"]


def history(slope: float) -> pd.DataFrame:
    """全系列が営業日ごとに slope（%相当）動く履歴。"""
    days = pd.bdate_range("2024-01-01", "2024-04-30")
    return pd.concat([pd.DataFrame({"series": s["id"], "date": days, "value": [100 + slope * i for i in range(len(days))]}) for s in MACRO["series"]])


def bars(freq: str, start="2024-04-01", end="2024-04-06") -> pd.DataFrame:
    t = pd.date_range(start, end, freq=freq, tz="UTC", inclusive="left")
    return pd.DataFrame({"time": t, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0})


class AvailabilityTest(unittest.TestCase):
    def test_friday_yield_is_not_usable_on_monday(self):
        out = available_dates(pd.Series(pd.to_datetime(["2024-03-08"])), "DFII10", PARAMS["availability"])
        self.assertEqual(out.iloc[0], pd.Timestamp("2024-03-12"))

    def test_weekly_index_waits_for_the_release_after_the_week(self):
        out = available_dates(pd.Series(pd.to_datetime(["2024-03-04", "2024-03-08"])), "DTWEXBGS", PARAMS["availability"])
        self.assertEqual(list(out), [pd.Timestamp("2024-03-13")] * 2)     # 公表は 03-11（月）20:15 UTC ごろ

    def test_score_ignores_observations_not_yet_available(self):
        base = history(0.2)
        changed = base.copy()
        changed.loc[changed["date"] >= "2024-04-02", "value"] = 1.0       # 04-03 時点では未公表
        day = date(2024, 4, 3)
        self.assertEqual(MacroScorer(base, PARAMS, MACRO).score(day), MacroScorer(changed, PARAMS, MACRO).score(day))


class SignalTest(unittest.TestCase):
    def signals(self, slope, hist=None):
        m15 = bars("15min")
        out = generate_macro_day_signals(bars("1h", start="2024-03-25"), m15, PARAMS, history(slope) if hist is None else hist)
        self.assertEqual(validate_signals(out, m15), [])
        return out

    def test_rising_yields_and_dollar_sell_once_a_day_at_entry_time(self):
        out = self.signals(0.2)
        self.assertFalse(out["enter_long"].any())
        times = out.loc[out["enter_short"], "time"]
        self.assertEqual(len(times), 5)
        self.assertEqual({t.strftime("%H:%M") for t in times}, {"06:45"})  # 06:45 の bar が 07:00 に確定
        self.assertAlmostEqual(out.loc[out["enter_short"], "stop_distance"].iloc[0], 6.0)

    def test_falling_yields_and_dollar_buy(self):
        out = self.signals(-0.2)
        self.assertEqual(int(out["enter_long"].sum()), 5)
        self.assertFalse(out["enter_short"].any())

    def test_no_trade_when_flat_or_stale(self):
        for hist in (history(0.0), history(0.2).query("date < '2024-03-01'")):
            out = self.signals(0, hist)
            self.assertFalse(out["enter_long"].any() or out["enter_short"].any())


if __name__ == "__main__":
    unittest.main()
