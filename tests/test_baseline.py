import copy
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from tests.test_backtest_tools import BT, MAX_DD, ZERO_COSTS, make_bars
from tools.backtest import protocol
from tools.backtest.baseline import RANDOM_REASON, build_random_signals, random_baseline
from tools.backtest.engine import run_backtest

N_BARS = 3000
STOP = 10.0


def random_walk(seed=0, n=N_BARS):
    rng = np.random.default_rng(seed)
    return 1000 + np.cumsum(rng.normal(0, 1.0, n))


def bars_from(path):
    return make_bars(path, highs=path + 0.3, lows=path - 0.3)


def signals_from(h4, enter, exit_at, side=1):
    n = len(h4)
    el, es = np.zeros(n, bool), np.zeros(n, bool)
    (el if side == 1 else es)[enter] = True
    xl, xs = np.zeros(n, bool), np.zeros(n, bool)
    (xl if side == 1 else xs)[exit_at] = True
    stop = np.full(n, np.nan)
    stop[enter] = STOP
    return pd.DataFrame({
        "time": h4["time"], "enter_long": el, "enter_short": es, "exit_long": xl, "exit_short": xs,
        "stop_distance": stop, "entry_reason": np.where(el | es, "test", ""),
    })


def run(h4, sig):
    return run_backtest(h4, sig, ZERO_COSTS, np.zeros(len(h4), bool))


class SimStub:
    def __init__(self, n):
        self.blocked, self.flat, self.max_stop, self.min_stop, self.penetration = np.zeros(n, bool), None, None, None, 0.0


class BuildSignalsTest(unittest.TestCase):
    def setUp(self):
        self.times = bars_from(random_walk())["time"]
        self.eligible = np.arange(100, 2000, 3)

    def build(self, tp=None, holds=np.array([4, 6])):
        rng = np.random.default_rng(5)
        return build_random_signals(N_BARS, self.times, self.eligible, 60, 0.7, np.array([5.0, 8.0]), holds, tp, rng)

    def test_entries_only_on_eligible_bars_with_requested_count_and_mix(self):
        sig = self.build()
        entries = np.flatnonzero((sig["enter_long"] | sig["enter_short"]).to_numpy())
        self.assertEqual(len(entries), 60)
        self.assertTrue(np.isin(entries, self.eligible).all())
        self.assertFalse((sig["enter_long"] & sig["enter_short"]).any())
        self.assertTrue(0.5 < sig["enter_long"].sum() / 60 < 0.9)
        self.assertTrue(set(sig.loc[sig["enter_long"] | sig["enter_short"], "stop_distance"]) <= {5.0, 8.0})
        self.assertTrue((sig.loc[entries, "entry_reason"] == RANDOM_REASON).all())

    def test_time_exit_when_no_target_and_target_when_there_is_one(self):
        no_tp = self.build(tp=None)
        self.assertTrue((no_tp["exit_long"] | no_tp["exit_short"]).any())
        self.assertTrue(no_tp["take_profit_distance"].isna().all())

        with_tp = self.build(tp=2.0)
        self.assertFalse((with_tp["exit_long"] | with_tp["exit_short"]).any())
        rows = with_tp[with_tp["enter_long"] | with_tp["enter_short"]]
        np.testing.assert_allclose(rows["take_profit_distance"], 2.0 * rows["stop_distance"])


class RandomBaselineTest(unittest.TestCase):
    def setUp(self):
        self.path = random_walk(seed=3)
        self.h4 = bars_from(self.path)
        self.sim = SimStub(N_BARS)
        self.mask = np.ones(N_BARS, bool)

    def baseline(self, sig, runs=150, seed=7, min_trades=20):
        trades = run(self.h4, sig)
        return trades, random_baseline(self.h4, sig, trades, ZERO_COSTS, self.sim, 0, N_BARS, self.mask, runs, seed, min_trades)

    def test_an_oracle_that_sees_the_future_is_clearly_better_than_random(self):
        # 未来の値を見てから買う（本番では look-ahead 検査で弾かれる）。ランダム入りより明確に良く出るはず
        winners = np.flatnonzero(self.path[4:] - self.path[1:-3] > 1.5)
        winners = winners[winners < N_BARS - 6]
        sig = signals_from(self.h4, winners, winners + 3)
        trades, result = self.baseline(sig)
        self.assertGreater(len(trades), 50)
        self.assertLess(result["p_value"], 0.05)
        self.assertGreater(result["strategy"]["expectancy_r"], result["random"]["expectancy_r_p95"])

    def test_a_random_strategy_is_not_distinguishable_from_the_baseline(self):
        rng = np.random.default_rng(99)
        eligible = np.arange(60, N_BARS - 60)
        sig = build_random_signals(N_BARS, self.h4["time"], eligible, 80, 0.5, np.array([STOP]), np.array([5]), None, rng)
        _, result = self.baseline(sig)
        self.assertGreater(result["p_value"], 0.05)

    def test_same_seed_gives_the_same_result(self):
        rng = np.random.default_rng(4)
        sig = build_random_signals(N_BARS, self.h4["time"], np.arange(60, 2900), 60, 0.5, np.array([STOP]), np.array([5]), None, rng)
        self.assertEqual(self.baseline(sig, runs=40, seed=11)[1], self.baseline(sig, runs=40, seed=11)[1])

    def test_too_few_trades_is_skipped_not_judged(self):
        sig = signals_from(self.h4, np.array([100, 500, 900]), np.array([103, 503, 903]))
        _, result = self.baseline(sig, min_trades=20)
        self.assertIn("skipped", result)

    def test_not_enough_eligible_bars_is_skipped(self):
        rng = np.random.default_rng(4)
        sig = build_random_signals(N_BARS, self.h4["time"], np.arange(60, 2900), 60, 0.5, np.array([STOP]), np.array([5]), None, rng)
        trades = run(self.h4, sig)
        tiny_mask = np.zeros(N_BARS, bool)
        tiny_mask[1000:1010] = True
        result = random_baseline(self.h4, sig, trades, ZERO_COSTS, self.sim, 0, N_BARS, tiny_mask, 20, 1, 20)
        self.assertIn("skipped", result)


class JudgeWithBaselineTest(unittest.TestCase):
    def report(self, baseline):
        return {
            "in_sample": {"trades": 80, "profit_factor": 1.5, "max_drawdown_pct": 5},
            "consistency": [{"net_r": 1}, {"net_r": 2}, {"net_r": 1}, {"net_r": 3}, {"net_r": 1}],
            "stress": {"profit_factor": 1.2}, "sensitivity": {"positive_share": 0.8},
            "assumptions": {"news_blackout_applied": True}, "controls": {}, "holdout": {"run": False},
            "random_baseline": baseline,
        }

    def baseline(self, p):
        return {"p_value": p, "strategy": {"expectancy_r": 0.2}, "random": {"expectancy_r_mean": 0.0}}

    def test_indistinguishable_from_random_fails(self):
        verdict = protocol.judge(self.report(self.baseline(0.4)), BT, MAX_DD)
        self.assertEqual(verdict["status"], protocol.STATUS_FAIL)
        self.assertTrue(any("ランダム" in f for f in verdict["fails"]))

    def test_clearly_better_than_random_does_not_fail_on_it(self):
        verdict = protocol.judge(self.report(self.baseline(0.01)), BT, MAX_DD)
        self.assertEqual(verdict["status"], protocol.STATUS_PENDING)

    def test_skipped_baseline_only_warns(self):
        verdict = protocol.judge(self.report({"skipped": "トレード数 5 < 20"}), BT, MAX_DD)
        self.assertEqual(verdict["status"], protocol.STATUS_PENDING)
        self.assertTrue(any("ランダム基準" in w for w in verdict["warnings"]))


class ProtocolIntegrationTest(unittest.TestCase):
    def test_report_contains_the_baseline(self):
        from tests.test_intraday_tools import pullback_frames
        from tools.strategy.loader import load_params, load_strategy

        cfg = copy.deepcopy(BT)
        cfg["baseline"].update(runs=15, min_trades=5)
        h1, m15 = pullback_frames(0.5, n_h1=1500, n_m15=4000)
        module, params = load_strategy("ema_pullback_loose_market"), load_params("ema_pullback_loose_market")
        info = {"point": 0.001, "swap_mode": 0, "volume_min": 0.01, "trade_tick_value": 0.1, "trade_tick_size": 0.001}
        with mock.patch.object(protocol, "_holdout_log_path"):
            report, _ = protocol.evaluate_frames("x", module, params, "XAUUSDm", h1, m15, info, None, cfg, {}, False, event_times=[])
        baseline = report["random_baseline"]
        self.assertTrue("skipped" in baseline or 0 < baseline["p_value"] <= 1)


if __name__ == "__main__":
    unittest.main()
