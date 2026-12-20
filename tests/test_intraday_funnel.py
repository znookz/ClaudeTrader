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


class LooseVersionTest(unittest.TestCase):
    def test_loose_params_change_only_the_two_conditions(self):
        strict, loose = load_params("ema_pullback_stop"), load_params("ema_pullback_loose_stop")
        self.assertEqual(loose["rsi_mode"], "above")
        self.assertFalse(loose["require_room"])
        same = {k: v for k, v in strict.items() if k not in ("rsi_mode", "require_room")}
        self.assertEqual({k: loose[k] for k in same}, same)

    def test_loose_gives_more_signals_and_valid_contract(self):
        from tools.strategy.base import validate_signals

        h1, m15 = pullback_frames(0.5)
        strict_params, loose_params = load_params("ema_pullback_stop"), load_params("ema_pullback_loose_stop")
        strict, loose = {}, {}
        generate_pullback_signals(h1, m15, strict_params, strict)
        sig = generate_pullback_signals(h1, m15, loose_params, loose)
        self.assertGreater(loose["accepted"], strict["accepted"])
        self.assertEqual(loose["no_room_for_target"], 0)
        self.assertEqual(validate_signals(sig, m15), [])
        self.assertTrue(sig.loc[sig["enter_long"], "entry_reason"].str.contains("RSI เหนือ").all())

    def test_loose_has_no_lookahead(self):
        from tests.test_intraday_tools import H1_HOURS
        from tools.strategy.checks import check_no_lookahead
        from tools.strategy.loader import load_strategy

        h1, m15 = pullback_frames(0.5)
        for method in ("stop", "market", "limit"):
            params, module = load_params(f"ema_pullback_loose_{method}"), load_strategy(f"ema_pullback_loose_{method}")
            self.assertEqual(check_no_lookahead(module.generate_signals, h1, m15, params, H1_HOURS, M15_HOURS), [], method)


if __name__ == "__main__":
    unittest.main()
