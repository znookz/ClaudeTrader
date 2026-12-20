import unittest

import numpy as np
import pandas as pd

from tools.analysis.config import load_analysis_config
from tools.analysis.indicators import atr
from tools.analysis.report import TREND_UP, analyze_trend, trend_series
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy
from tools.strategy.mtf import attach_closed_bars

ANALYSIS = load_analysis_config()
PARAMS = load_params("donchian_trend")
STRATEGY = load_strategy("donchian_trend")
D1_HOURS = PARAMS["timeframe_hours"]["D1"]
H4_HOURS = PARAMS["timeframe_hours"]["H4"]
D1_BARS = 900
H4_BARS = 1499  # 切り取り位置が日の途中になるよう 6 の倍数にしない


def make_d1(drift: float = 2.0, n: int = D1_BARS, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 1000 + np.cumsum(drift + rng.normal(0, 0.5, n))
    return pd.DataFrame(
        {
            "time": pd.date_range("2022-01-03", periods=n, freq="D", tz="UTC"),
            "open": close, "high": close + 1, "low": close - 1, "close": close,
        }
    )


def make_h4(start, close: np.ndarray) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "time": pd.date_range(start, periods=len(close), freq="4h", tz="UTC"),
            "open": close, "high": close, "low": close, "close": close,
        }
    )


def random_h4(d1: pd.DataFrame, n: int = H4_BARS, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 1500 + np.cumsum(rng.normal(0.3, 2.0, n))
    h4 = make_h4(d1["time"].iloc[500], close)
    h4["high"], h4["low"] = close + 1, close - 1
    return h4


class AlignmentTest(unittest.TestCase):
    def test_h4_uses_only_closed_d1_bar(self):
        d1 = pd.DataFrame(
            {"time": pd.to_datetime(["2024-01-01", "2024-01-02"], utc=True), "label": ["day1", "day2"]}
        )
        h4 = pd.DataFrame(
            {"time": pd.to_datetime(["2024-01-02 16:00", "2024-01-02 20:00"], utc=True)}
        )
        out = attach_closed_bars(h4, d1, H4_HOURS, D1_HOURS, ["label"])
        # 16:00 の bar は 20:00 に確定 → day2 はまだ確定していない
        self.assertEqual(out["label"].tolist(), ["day1", "day2"])

    def test_before_first_closed_d1_is_nan(self):
        d1 = pd.DataFrame({"time": pd.to_datetime(["2024-01-02"], utc=True), "label": ["day2"]})
        h4 = pd.DataFrame({"time": pd.to_datetime(["2024-01-02 08:00"], utc=True)})
        self.assertTrue(attach_closed_bars(h4, d1, H4_HOURS, D1_HOURS, ["label"])["label"].isna().all())


class TrendSeriesTest(unittest.TestCase):
    def test_matches_scalar_classifier_on_last_bar(self):
        d1 = make_d1()
        self.assertEqual(trend_series(d1, ANALYSIS["trend"]).iloc[-1], analyze_trend(d1, ANALYSIS["trend"])["trend"])

    def test_warmup_is_range(self):
        out = trend_series(make_d1(), ANALYSIS["trend"], warmup_bars=400)
        self.assertTrue((out.iloc[:400] == "range").all())


class DonchianTest(unittest.TestCase):
    def setUp(self):
        self.d1 = make_d1()
        self.h4 = random_h4(self.d1)

    def test_signals_satisfy_contract(self):
        signals = STRATEGY.generate_signals(self.d1, self.h4, PARAMS)
        self.assertEqual(validate_signals(signals, self.h4), [])

    def test_no_lookahead(self):
        problems = check_no_lookahead(STRATEGY.generate_signals, self.d1, self.h4, PARAMS, D1_HOURS, H4_HOURS)
        self.assertEqual(problems, [])

    def test_breakout_in_uptrend_enters_long_with_atr_stop(self):
        close = np.full(300, 1500.0)
        close[200] = 1520.0  # 20 本高値を明確に上抜く
        h4 = make_h4(self.d1["time"].iloc[500], close)
        self.assertEqual(trend_series(self.d1, PARAMS["trend"]).iloc[499], TREND_UP)

        signals = STRATEGY.generate_signals(self.d1, h4, PARAMS)
        self.assertEqual(signals.index[signals["enter_long"]].tolist(), [200])
        self.assertFalse(signals["enter_short"].any())
        expected = PARAMS["stop_atr_multiple"] * atr(h4, PARAMS["atr_period"]).iloc[200]
        self.assertAlmostEqual(signals.loc[200, "stop_distance"], expected)

    def test_no_entries_against_d1_trend(self):
        d1_down = make_d1(drift=-2.0)
        signals = STRATEGY.generate_signals(d1_down, random_h4(d1_down), PARAMS)
        self.assertFalse(signals["enter_long"].any())


class ContractTest(unittest.TestCase):
    def test_validate_catches_bad_stop_and_double_entry(self):
        h4 = make_h4("2024-01-01", np.full(5, 100.0))
        signals = pd.DataFrame(
            {
                "time": h4["time"],
                "enter_long": [True, False, False, False, False],
                "enter_short": [True, False, False, False, False],
                "exit_long": False, "exit_short": False,
                "stop_distance": [np.nan, np.nan, np.nan, np.nan, np.nan],
                "entry_reason": "",
            }
        )
        errors = validate_signals(signals, h4)
        self.assertEqual(len(errors), 3)  # 両建て / stop 不正 / 理由が空

    def test_lookahead_check_catches_future_peek(self):
        h4 = make_h4("2022-01-03", 1000 + np.arange(H4_BARS, dtype=float))
        d1 = make_d1()

        def cheat(d1_, h4_, params):
            out = STRATEGY.generate_signals(d1_, h4_, params)
            out["enter_long"] = (h4_["close"].shift(-1) > h4_["close"]).fillna(False).astype(bool)
            out["stop_distance"] = 1.0
            return out

        self.assertTrue(check_no_lookahead(cheat, d1, h4, PARAMS, D1_HOURS, H4_HOURS))

    def test_lookahead_check_catches_forming_d1_bar(self):
        d1 = make_d1()
        h4 = random_h4(d1)

        def cheat(d1_, h4_, params):
            # 形成中の日足を始値時刻で結合して使う（やってはいけない例）
            aligned = pd.merge_asof(
                h4_[["time"]].assign(time=h4_["time"].dt.as_unit("ns")),
                d1_[["time", "close"]].assign(time=d1_["time"].dt.as_unit("ns")),
                on="time", direction="backward",
            )
            out = STRATEGY.generate_signals(d1_, h4_, params)
            out["enter_long"] = True
            out["stop_distance"] = aligned["close"].to_numpy()
            return out

        self.assertTrue(check_no_lookahead(cheat, d1, h4, PARAMS, D1_HOURS, H4_HOURS))


class LoaderTest(unittest.TestCase):
    def test_params_include_shared_config(self):
        for key in ("trend", "timeframes", "timeframe_hours", "entry_window"):
            self.assertIn(key, PARAMS)

    def test_missing_strategy_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_strategy("does_not_exist")


if __name__ == "__main__":
    unittest.main()
