import unittest

import numpy as np
import pandas as pd

from tests.test_orb import h1_for
from tests.test_smc import zigzag
from tools.strategy.base import validate_signals
from tools.strategy.loader import load_params, load_strategy
from tools.strategy.swing_pullback import combined_trend, generate_swing_pullback_signals, h4_from_h1
from tools.strategy.checks import check_no_lookahead

PARAMS = {**load_params("swing_pullback"), "swing_window": 2}


def up_path():
    """100 -> 112(高値) -> 106(押し安値) -> 114 -> 109（押しで安値 106 の上 3 ほど）。"""
    return zigzag([(0, 100), (6, 112), (12, 106), (18, 114), (24, 109)])


class H4BuildTest(unittest.TestCase):
    def test_four_h1_bars_make_one_h4_and_incomplete_groups_are_dropped(self):
        t = pd.date_range("2024-01-10 00:00", periods=9, freq="1h", tz="UTC")
        h1 = pd.DataFrame({"time": t, "open": range(9), "high": [x + 2 for x in range(9)], "low": [x - 1 for x in range(9)], "close": [x + 1 for x in range(9)]})
        h4 = h4_from_h1(h1)
        self.assertEqual(len(h4), 2)                                    # 00-03 と 04-07。08 は 1 本だけなので捨てる
        self.assertEqual(h4["open"].iloc[0], 0)
        self.assertEqual(h4["close"].iloc[0], 4)
        self.assertEqual(h4["high"].iloc[1], 9)
        self.assertEqual(h4["low"].iloc[1], 3)


class SwingPullbackTest(unittest.TestCase):
    def signals(self, m15, params=PARAMS, trend=(True, False), diag=None):
        import tools.strategy.swing_pullback as mod
        original = mod.combined_trend
        n = len(m15)
        mod.combined_trend = lambda h1, m, p: (np.full(n, trend[0]), np.full(n, trend[1]))
        try:
            return generate_swing_pullback_signals(h1_for(m15), m15, params, diag)
        finally:
            mod.combined_trend = original

    def test_uptrend_places_limit_buy_at_last_swing_low_with_swing_high_target(self):
        m15 = up_path()
        diag = {}
        out = self.signals(m15, diag=diag)
        self.assertEqual(validate_signals(out, m15), [])
        longs = np.flatnonzero(out["enter_long"].to_numpy())
        self.assertGreaterEqual(len(longs), 1, diag)
        t = longs[0]
        self.assertEqual(out["entry_type"].iloc[t], "limit")
        self.assertAlmostEqual(out["entry_price"].iloc[t], 106.0 - 0.3, delta=0.35)   # 直近の確定スイング安値
        self.assertAlmostEqual(out["entry_price"].iloc[t] - out["stop_price"].iloc[t], out["stop_distance"].iloc[t])
        self.assertGreater(out["take_profit_distance"].iloc[t], out["stop_distance"].iloc[t])   # 1R 超
        self.assertLessEqual(out["take_profit_distance"].iloc[t], 3.0 * out["stop_distance"].iloc[t] + 1e-9)
        self.assertEqual(out["entry_expiry_bars"].iloc[t], PARAMS["limit_expiry_bars"])
        self.assertFalse(out["enter_short"].any())

    def test_each_swing_low_is_used_once(self):
        out = self.signals(up_path())
        levels = out.loc[out["enter_long"], "entry_price"].round(6)
        self.assertEqual(len(levels), len(set(levels)))

    def test_no_trade_when_trend_does_not_agree(self):
        out = self.signals(up_path(), trend=(False, False))
        self.assertFalse(out["enter_long"].any() or out["enter_short"].any())

    def test_downtrend_mirrors_to_limit_sell_at_swing_high(self):
        m15 = zigzag([(0, 120), (6, 108), (12, 114), (18, 106), (24, 111)])
        out = self.signals(m15, trend=(False, True))
        shorts = np.flatnonzero(out["enter_short"].to_numpy())
        self.assertGreaterEqual(len(shorts), 1)
        t = shorts[0]
        self.assertGreater(out["stop_price"].iloc[t], out["entry_price"].iloc[t])
        self.assertFalse(out["enter_long"].any())

    def test_price_too_close_to_the_level_is_skipped(self):
        diag = {}
        out = self.signals(up_path(), params={**PARAMS, "min_pullback_atr": 1000.0}, diag=diag)
        self.assertFalse(out["enter_long"].any())
        self.assertGreaterEqual(diag["pullback_out_of_range"], 1)

    def test_session_gate(self):
        m15 = zigzag([(0, 100), (6, 112), (12, 106), (18, 114), (24, 109)], start="2024-01-10 17:00")
        out = self.signals(m15)
        self.assertFalse(out["enter_long"].any())

    def test_combined_trend_needs_both_timeframes(self):
        m15 = up_path()
        h1 = h1_for(m15)
        up, down = combined_trend(h1, m15, {**PARAMS, "timeframe_hours": load_params("swing_pullback")["timeframe_hours"]})
        self.assertEqual(len(up), len(m15))
        self.assertFalse((up & down).any())

    def test_no_lookahead(self):
        module = load_strategy("swing_pullback")
        m15 = up_path()
        self.assertEqual(check_no_lookahead(module.generate_signals, h1_for(m15), m15, PARAMS, 1, 0.25), [])


if __name__ == "__main__":
    unittest.main()
