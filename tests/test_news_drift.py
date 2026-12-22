import unittest

import numpy as np
import pandas as pd

from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params
from tools.strategy.news_drift import generate_news_drift_signals

PARAMS = load_params("news_drift")
RELEASE = pd.Timestamp("2024-04-10 12:30", tz="UTC")


def frame(freq, closes_from=None, step=0.0):
    t = pd.date_range("2024-04-08", "2024-04-11", freq=freq, tz="UTC", inclusive="left")
    close = np.full(len(t), 100.0)
    if closes_from is not None:
        after = t >= closes_from
        close[after] = 100.0 + step
    return pd.DataFrame({"time": t, "open": close, "high": close + 1, "low": close - 1, "close": close})


class NewsDriftTest(unittest.TestCase):
    def signals(self, step, release=RELEASE):
        m15 = frame("15min", release, step)
        out = generate_news_drift_signals(frame("1h"), m15, PARAMS, [(release, "CPI")])
        self.assertEqual(validate_signals(out, m15), [])
        return out

    def test_follows_the_first_move_once_30_minutes_after_the_release(self):
        for step, column in ((8.0, "enter_long"), (-8.0, "enter_short")):
            out = self.signals(step)
            hits = out[out["enter_long"] | out["enter_short"]]
            self.assertEqual(len(hits), 1)
            self.assertTrue(hits[column].iloc[0])
            self.assertEqual(hits["time"].iloc[0] + pd.Timedelta(minutes=15), RELEASE + pd.Timedelta(minutes=30))
            self.assertAlmostEqual(hits["stop_distance"].iloc[0], 8.0)      # 最初の値動き全部を戻したら撤退
            self.assertEqual(hits["max_hold_bars"].iloc[0], 4)
            self.assertIn("CPI", hits["entry_reason"].iloc[0])

    def test_small_move_uses_the_atr_stop(self):
        out = self.signals(0.5)
        self.assertAlmostEqual(out["stop_distance"].dropna().iloc[0], 2.0)

    def test_no_move_or_too_late_in_the_day_means_no_trade(self):
        for out in (self.signals(0.0), self.signals(8.0, pd.Timestamp("2024-04-10 19:30", tz="UTC"))):
            self.assertFalse((out["enter_long"] | out["enter_short"]).any())

    def test_no_lookahead(self):
        generate = lambda h1, m15, p: generate_news_drift_signals(h1, m15, p, [(RELEASE, "CPI")])
        self.assertEqual(check_no_lookahead(generate, frame("1h"), frame("15min", RELEASE, 8.0), PARAMS, 1, 0.25), [])


if __name__ == "__main__":
    unittest.main()
