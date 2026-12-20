import unittest

import numpy as np
import pandas as pd

from tools.analysis import levels
from tools.analysis.config import load_analysis_config
from tools.data.config import load_market_config
from tools.analysis.indicators import adx, atr, pivots
from tools.analysis.report import (
    ALIGNED, CONFLICT, MIXED, REGIME_HIGH, TREND_DOWN, TREND_RANGE, TREND_UP,
    alignment, analyze, analyze_trend, analyze_volatility,
)

CFG = load_analysis_config()
XAU_SYMBOL = load_market_config()["market"]["symbols"][0]
BARS = 600


def make_df(close: np.ndarray, freq: str, spread: float = 1.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "time": pd.date_range("2022-01-03", periods=len(close), freq=freq, tz="UTC"),
            "open": close,
            "high": close + spread,
            "low": close - spread,
            "close": close,
        }
    )


def trending(drift: float, n: int = BARS, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 1000 + np.cumsum(drift + rng.normal(0, 0.5, n))


def ranging(n: int = BARS) -> np.ndarray:
    return 1000 + 5 * np.sin(2 * np.pi * np.arange(n) / 20)


class IndicatorTest(unittest.TestCase):
    def test_atr_of_constant_range(self):
        df = make_df(np.full(100, 100.0), "D", spread=1.0)  # high-low = 2
        self.assertAlmostEqual(float(atr(df, 14).iloc[-1]), 2.0)

    def test_adx_high_in_trend_low_in_range(self):
        self.assertGreater(float(adx(make_df(trending(2.0), "D"), 14).iloc[-1]), CFG["trend"]["adx_trend_above"])
        self.assertLess(float(adx(make_df(ranging(), "D"), 14).iloc[-1]), CFG["trend"]["adx_trend_above"])

    def test_pivot_high_found_and_tail_excluded(self):
        high = np.full(30, 10.0) + np.arange(30) * 0.0
        high[10] = 20.0   # 確定する pivot
        high[28] = 30.0   # 後ろに window 本そろわない → 対象外
        df = pd.DataFrame({"high": high, "low": high - 5})
        highs, _ = pivots(df, window=3)
        self.assertEqual([i for i, _ in highs], [10])

    def test_pivots_never_change_when_future_bars_added(self):
        rng = np.random.default_rng(1)
        df = make_df(1000 + np.cumsum(rng.normal(0, 1, 400)), "D")
        window = CFG["levels"]["pivot_window"]
        full_highs, full_lows = pivots(df, window)
        part_highs, part_lows = pivots(df.iloc[:250], window)
        self.assertTrue(set(part_highs) <= set(full_highs))
        self.assertTrue(set(part_lows) <= set(full_lows))


class TrendTest(unittest.TestCase):
    def test_uptrend(self):
        self.assertEqual(analyze_trend(make_df(trending(2.0), "D"), CFG["trend"])["trend"], TREND_UP)

    def test_downtrend(self):
        self.assertEqual(analyze_trend(make_df(trending(-2.0), "D"), CFG["trend"])["trend"], TREND_DOWN)

    def test_range(self):
        self.assertEqual(analyze_trend(make_df(ranging(), "D"), CFG["trend"])["trend"], TREND_RANGE)

    def test_alignment(self):
        self.assertEqual(alignment(TREND_UP, TREND_UP), ALIGNED)
        self.assertEqual(alignment(TREND_UP, TREND_DOWN), CONFLICT)
        self.assertEqual(alignment(TREND_UP, TREND_RANGE), MIXED)


class VolatilityTest(unittest.TestCase):
    def test_expanding_ranges_give_high_regime(self):
        close = np.full(BARS, 1000.0)
        d1 = make_df(close, "D")
        d1["high"] = close + np.linspace(1, 30, BARS)
        d1["low"] = close - np.linspace(1, 30, BARS)
        v = analyze_volatility(d1, make_df(close, "4h"), CFG["volatility"])
        self.assertEqual(v["regime"], REGIME_HIGH)
        self.assertGreater(v["atr_percentile"], CFG["volatility"]["high_percentile"])


class LevelsTest(unittest.TestCase):
    def test_cluster_merges_close_prices(self):
        out = levels.cluster_prices([100.0, 100.2, 105.0], tolerance=0.5)
        self.assertEqual([c["touches"] for c in out], [2, 1])
        self.assertAlmostEqual(out[0]["price"], 100.1)

    def test_round_numbers_bracket_price(self):
        prices = [r["price"] for r in levels.round_numbers(1923.0, 50)]
        self.assertEqual(prices, [1900, 1950])

    def test_previous_day_and_week(self):
        # 2022-01-03 (月) 開始の 20 日分。最終 bar の 1 つ前の ISO 週が前週。
        d1 = make_df(1000 + np.arange(20, dtype=float), "D")
        items = {i["label"]: i["price"] for i in levels.previous_day_week(d1)}
        last_week = d1["time"].iloc[-1].isocalendar().week
        prev = d1[d1["time"].dt.isocalendar()["week"] == last_week - 1]
        self.assertEqual(items["prev_day_high"], float(d1["high"].iloc[-1]))
        self.assertEqual(items["prev_week_high"], float(prev["high"].max()))
        self.assertEqual(items["prev_week_low"], float(prev["low"].min()))


class AnalyzeTest(unittest.TestCase):
    def test_end_to_end_structure(self):
        d1 = make_df(trending(2.0), "D")
        h4 = make_df(trending(0.5, n=1500, seed=3), "4h")
        view = analyze(XAU_SYMBOL, d1, h4, CFG)
        price = view["signal"]["close"]
        self.assertTrue(all(l["price"] < price for l in view["levels"]["support"]))
        self.assertTrue(all(l["price"] >= price for l in view["levels"]["resistance"]))
        self.assertLessEqual(len(view["levels"]["support"]), CFG["levels"]["max_levels_per_side"])
        self.assertIn(view["alignment"], (ALIGNED, CONFLICT, MIXED))

    def test_too_few_bars_rejected(self):
        short = make_df(trending(1.0, n=50), "D")
        with self.assertRaises(ValueError):
            analyze(XAU_SYMBOL, short, short, CFG)


if __name__ == "__main__":
    unittest.main()
