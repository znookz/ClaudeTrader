import unittest

import numpy as np

from tests.test_intraday_tools import M15_HOURS, pullback_frames
from tools.strategy.loader import load_params
from tools.strategy.pullback import generate_pullback_signals


class FunnelTest(unittest.TestCase):
    def test_funnel_counts_are_consistent_and_do_not_change_the_signals(self):
        h1, m15 = pullback_frames(0.5)
        params = load_params("ema_pullback_stop")
        diag = {}
        with_diag = generate_pullback_signals(h1, m15, params, diag)
        without = generate_pullback_signals(h1, m15, params)
        self.assertTrue(with_diag.equals(without))

        start = diag["regime_and_touch_and_rsi_and_candle_in_session"]
        dropped = diag["no_valid_swing"] + diag["stop_on_wrong_side"] + diag["no_room_for_target"]
        self.assertEqual(start - dropped, diag["accepted"])
        self.assertEqual(diag["accepted"], int(with_diag["enter_long"].sum() + with_diag["enter_short"].sum()))

    def test_major_level_uses_a_wider_pivot_window_than_the_stop_swing(self):
        params = load_params("ema_pullback_stop")
        self.assertGreater(params["resistance_pivot_window"], params["pivot_window"])

    def test_wider_room_window_keeps_more_signals_than_tiny_pivots(self):
        # 小さい pivot (3 本) を『重要な高値』に使うと、ほぼ全シグナルが余地なしで落ちていた（実データで 95%）
        h1, m15 = pullback_frames(0.5)
        base = load_params("ema_pullback_stop")
        wide, tiny = {}, {}
        generate_pullback_signals(h1, m15, base, wide)
        generate_pullback_signals(h1, m15, {**base, "resistance_pivot_window": base["pivot_window"]}, tiny)
        self.assertGreaterEqual(wide["accepted"], tiny["accepted"])


if __name__ == "__main__":
    unittest.main()
