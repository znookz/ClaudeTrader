import unittest

import numpy as np

from tests.test_orb import h1_for
from tests.test_smc import zigzag
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy
from tools.strategy.structure_break import generate_structure_break_signals

PARAMS = {**load_params("structure_break"), "swing_window": 2}
UP_THEN_BREAK = [(0, 100), (6, 112), (12, 106), (18, 118), (24, 111), (29, 116), (36, 100)]


class StructureBreakTest(unittest.TestCase):
    def signals(self, m15, params=PARAMS):
        out = generate_structure_break_signals(m15, params)
        self.assertEqual(validate_signals(out, m15), [])
        return out

    def test_close_below_support_after_an_uptrend_sells_one_to_one(self):
        m15 = zigzag(UP_THEN_BREAK)
        out = self.signals(m15)
        hits = np.flatnonzero(out["enter_short"].to_numpy())
        self.assertEqual(len(hits), 1)
        t = hits[0]
        self.assertLess(m15["close"].iloc[t], 111)
        self.assertGreater(out["stop_price"].iloc[t], max(m15["high"].iloc[t - 1], m15["high"].iloc[t]))
        self.assertAlmostEqual(out["take_profit_distance"].iloc[t], out["stop_distance"].iloc[t])
        self.assertFalse(out["enter_long"].any())

    def test_mirrored_for_a_downtrend(self):
        out = self.signals(zigzag([(t, 220 - px) for t, px in UP_THEN_BREAK]))
        self.assertEqual((int(out["enter_long"].sum()), int(out["enter_short"].sum())), (1, 0))

    def test_no_signal_while_support_holds(self):
        out = self.signals(zigzag(UP_THEN_BREAK[:-1] + [(36, 125)]))
        self.assertFalse(out["enter_short"].any())

    def test_session_gate(self):
        out = self.signals(zigzag(UP_THEN_BREAK, start="2024-01-10 11:00"))   # ブレイクが 19:00 以降になる
        self.assertFalse((out["enter_long"] | out["enter_short"]).any())

    def test_no_lookahead(self):
        m15 = zigzag(UP_THEN_BREAK)
        self.assertEqual(check_no_lookahead(load_strategy("structure_break").generate_signals, h1_for(m15), m15, PARAMS, 1, 0.25), [])


if __name__ == "__main__":
    unittest.main()
