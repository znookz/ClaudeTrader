import unittest

import numpy as np
import pandas as pd

from tools.analysis.indicators import atr
from tools.analysis.report import TREND_RANGE, trend_series
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy

PARAMS = load_params("bollinger_range")
STRATEGY = load_strategy("bollinger_range")
D1_HOURS = PARAMS["timeframe_hours"]["D1"]
H4_HOURS = PARAMS["timeframe_hours"]["H4"]
WARMUP = PARAMS["trend"]["ema_slow"] * 2
D1_BARS = 900
H4_BARS = 1499  # 切り取り位置が日の途中になるよう 6 の倍数にしない


def d1_range(n: int = D1_BARS) -> pd.DataFrame:
    close = 1000 + 5 * np.sin(2 * np.pi * np.arange(n) / 20)
    return pd.DataFrame(
        {"time": pd.date_range("2022-01-03", periods=n, freq="D", tz="UTC"),
         "open": close, "high": close + 1, "low": close - 1, "close": close}
    )


def d1_trending(drift: float = 2.0, n: int = D1_BARS) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    close = 1000 + np.cumsum(drift + rng.normal(0, 0.5, n))
    return pd.DataFrame(
        {"time": pd.date_range("2022-01-03", periods=n, freq="D", tz="UTC"),
         "open": close, "high": close + 1, "low": close - 1, "close": close}
    )


def h4_from(d1: pd.DataFrame, day_index: int, close: np.ndarray) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "time": pd.date_range(d1["time"].iloc[day_index], periods=len(close), freq="4h", tz="UTC"),
            "open": close, "high": close + 0.5, "low": close - 0.5, "close": close, "spread": 10,
        }
    )


def noisy_h4(d1: pd.DataFrame, day_index: int = 500, n: int = H4_BARS) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    return h4_from(d1, day_index, 1000 + np.cumsum(rng.normal(0, 2.0, n)))


class RegimeFixtureTest(unittest.TestCase):
    def test_fixtures_have_the_regime_the_tests_assume(self):
        self.assertEqual(trend_series(d1_range(), PARAMS["trend"]).iloc[-1], TREND_RANGE)
        self.assertNotEqual(trend_series(d1_trending(), PARAMS["trend"]).iloc[-1], TREND_RANGE)


class BollingerRangeTest(unittest.TestCase):
    def setUp(self):
        self.d1 = d1_range()

    def test_signals_satisfy_contract(self):
        h4 = noisy_h4(self.d1)
        signals = STRATEGY.generate_signals(self.d1, h4, PARAMS)
        self.assertEqual(validate_signals(signals, h4), [])
        self.assertTrue(signals["enter_long"].any() and signals["enter_short"].any())

    def test_no_lookahead(self):
        h4 = noisy_h4(self.d1)
        problems = check_no_lookahead(STRATEGY.generate_signals, self.d1, h4, PARAMS, D1_HOURS, H4_HOURS)
        self.assertEqual(problems, [])

    def test_drop_below_lower_band_enters_long_with_atr_stop_and_reason(self):
        calm = 1000 + np.sin(np.arange(60) * 0.9)
        close = np.concatenate([calm, [988.0], np.full(5, 1000.0)])
        h4 = h4_from(self.d1, 500, close)
        signals = STRATEGY.generate_signals(self.d1, h4, PARAMS)

        self.assertTrue(signals.loc[60, "enter_long"])
        self.assertFalse(signals["enter_short"].any())
        expected = PARAMS["stop_atr_multiple"] * atr(h4, PARAMS["atr_period"]).iloc[60]
        self.assertAlmostEqual(signals.loc[60, "stop_distance"], expected)
        self.assertIn("Bollinger ล่าง", signals.loc[60, "entry_reason"])
        self.assertTrue(signals.loc[61:, "exit_long"].iloc[-1])  # 平均に戻ったら決済

    def test_spike_above_upper_band_enters_short(self):
        calm = 1000 + np.sin(np.arange(60) * 0.9)
        h4 = h4_from(self.d1, 500, np.concatenate([calm, [1012.0]]))
        signals = STRATEGY.generate_signals(self.d1, h4, PARAMS)
        self.assertTrue(signals.loc[60, "enter_short"])
        self.assertIn("Bollinger บน", signals.loc[60, "entry_reason"])

    def test_no_entries_when_d1_is_trending(self):
        d1 = d1_trending()
        signals = STRATEGY.generate_signals(d1, noisy_h4(d1), PARAMS)
        self.assertFalse(signals["enter_long"].any() or signals["enter_short"].any())

    def test_no_entries_during_d1_warmup(self):
        # D1 の warm-up 期間 (先頭 WARMUP 本) は range 扱いだが、取引してはいけない
        h4 = noisy_h4(self.d1, day_index=50, n=6 * (WARMUP - 100))
        signals = STRATEGY.generate_signals(self.d1, h4, PARAMS)
        self.assertFalse(signals["enter_long"].any() or signals["enter_short"].any())

    def test_exit_when_regime_leaves_range(self):
        d1 = d1_trending()
        signals = STRATEGY.generate_signals(d1, noisy_h4(d1), PARAMS)
        self.assertTrue(signals["exit_long"].iloc[-1] and signals["exit_short"].iloc[-1])


if __name__ == "__main__":
    unittest.main()
