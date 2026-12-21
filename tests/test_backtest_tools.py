import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from tools.backtest import protocol
from tools.backtest.config import load_backtest_config
from tools.backtest.costs import Costs, build_costs, rollover_charges
from tools.backtest.engine import blackout_mask, run_backtest
from tools.backtest.metrics import summarize
from tools.risk.config import load_risk_config

BT = load_backtest_config()
MAX_DD = load_risk_config()["limits"]["max_drawdown_pct"]
POINT = 0.01
ZERO_COSTS = Costs(
    point=POINT, swap_long_points=0, swap_short_points=0, rollover3days=3, rollover_hour_utc=21,
    slippage_spread_multiple=0, stop_slippage_spread_multiple=0, commission_points=0,
)
STOP = 10.0


def make_bars(opens, highs=None, lows=None, closes=None, spread=0, start="2024-01-01"):
    o = np.asarray(opens, float)
    return pd.DataFrame(
        {
            "time": pd.date_range(start, periods=len(o), freq="4h", tz="UTC"),
            "open": o,
            "high": np.asarray(highs if highs is not None else o, float),
            "low": np.asarray(lows if lows is not None else o, float),
            "close": np.asarray(closes if closes is not None else o, float),
            "spread": spread,
        }
    )


def make_signals(h4, enter_long=(), enter_short=(), exit_long=(), exit_short=(), stop=STOP):
    n = len(h4)

    def flags(idx):
        a = np.zeros(n, bool)
        a[list(idx)] = True
        return a

    el, es = flags(enter_long), flags(enter_short)
    return pd.DataFrame(
        {
            "time": h4["time"], "enter_long": el, "enter_short": es,
            "exit_long": flags(exit_long), "exit_short": flags(exit_short),
            "stop_distance": np.where(el | es, stop, np.nan),
            "entry_reason": np.where(el | es, "テスト理由", ""),
        }
    )


def run(h4, signals, costs=ZERO_COSTS, blocked=None):
    return run_backtest(h4, signals, costs, np.zeros(len(h4), bool) if blocked is None else blocked)


class EngineTest(unittest.TestCase):
    def test_long_exit_on_signal_fills_at_next_open(self):
        h4 = make_bars([100, 100, 105, 110, 112, 112])
        t = run(h4, make_signals(h4, enter_long=[0], exit_long=[3]))
        self.assertEqual(len(t), 1)
        # 判断 bar 0 → 約定 bar 1 の始値 100。bar 3 で出口判断 → bar 4 の始値 112
        self.assertEqual(t.loc[0, "entry_price"], 100)
        self.assertEqual(t.loc[0, "exit_price"], 112)
        self.assertAlmostEqual(t.loc[0, "net_r"], 12 / STOP)
        self.assertEqual(t.loc[0, "entry_reason"], "テスト理由")

    def test_long_stop_hit_gives_minus_one_r(self):
        h4 = make_bars([100, 100, 100, 100], lows=[100, 100, 89, 89])
        t = run(h4, make_signals(h4, enter_long=[0]))
        self.assertEqual(t.loc[0, "exit_reason"], "stop")
        self.assertAlmostEqual(t.loc[0, "net_r"], -1.0)

    def test_gap_through_stop_fills_at_open_worse_than_minus_one(self):
        h4 = make_bars([100, 100, 85, 85], lows=[100, 100, 85, 85])
        t = run(h4, make_signals(h4, enter_long=[0]))
        self.assertEqual(t.loc[0, "exit_price"], 85)
        self.assertAlmostEqual(t.loc[0, "net_r"], -1.5)

    def test_stop_checked_on_entry_bar(self):
        h4 = make_bars([100, 100, 100], lows=[100, 80, 80])
        t = run(h4, make_signals(h4, enter_long=[0]))
        self.assertEqual(t.loc[0, "exit_reason"], "stop")
        self.assertEqual(t.loc[0, "bars_held"], 0)

    def test_short_stop_uses_ask_high(self):
        # 売りの stop は ask（= high + spread）で判定。spread 2.0 → high 108.5 + 2.0 >= 110
        h4 = make_bars([100, 100, 100], highs=[100, 100, 108.5], spread=200)
        t = run(h4, make_signals(h4, enter_short=[0]))
        self.assertEqual(t.loc[0, "exit_reason"], "stop")

    def test_round_trip_spread_cost_long(self):
        h4 = make_bars([100, 100, 100, 100], spread=100)  # spread = 1.0
        t = run(h4, make_signals(h4, enter_long=[0], exit_long=[1]))
        # ask で買い（101）、bid で売り（100）→ -1.0 / 10
        self.assertAlmostEqual(t.loc[0, "net_r"], -0.1)
        self.assertAlmostEqual(t.loc[0, "gross_r"], 0.0)
        self.assertAlmostEqual(t.loc[0, "cost_r"], 0.1)

    def test_round_trip_spread_cost_short(self):
        h4 = make_bars([100, 100, 100, 100], spread=100)
        t = run(h4, make_signals(h4, enter_short=[0], exit_short=[1]))
        self.assertAlmostEqual(t.loc[0, "net_r"], -0.1)

    def test_slippage_adds_cost(self):
        costs = Costs(**{**ZERO_COSTS.__dict__, "slippage_spread_multiple": 0.5})
        h4 = make_bars([100, 100, 100, 100], spread=100)
        t = run(h4, make_signals(h4, enter_long=[0], exit_long=[1]), costs)
        self.assertAlmostEqual(t.loc[0, "net_r"], -(1.0 + 0.5 + 0.5) / STOP)

    def test_no_new_entry_while_in_position(self):
        h4 = make_bars([100] * 6)
        t = run(h4, make_signals(h4, enter_long=[0, 1, 2]))
        self.assertEqual(len(t), 1)
        self.assertEqual(t.loc[0, "exit_reason"], "end_of_data")

    def test_blackout_cancels_entry(self):
        h4 = make_bars([100] * 4)
        blocked = np.array([False, True, False, False])
        self.assertEqual(len(run(h4, make_signals(h4, enter_long=[0]), blocked=blocked)), 0)

    def test_blackout_mask_from_windows(self):
        h4 = make_bars([100] * 6)
        t0 = h4["time"].iloc[2]
        mask = blackout_mask(h4["time"], [(t0 - pd.Timedelta(hours=1), t0 + pd.Timedelta(hours=1))])
        self.assertEqual(mask.tolist(), [False, False, True, False, False, False])

    def test_swap_charged_per_rollover_with_triple_wednesday(self):
        costs = Costs(**{**ZERO_COSTS.__dict__, "swap_long_points": -100})  # -1.0 / rollover
        # 2024-01-02 (火) 00:00 から 2024-01-04 (木) まで保有 → 火 21:00 (x1) と 水 21:00 (x3)
        h4 = make_bars([100] * 14, start="2024-01-02")
        t = run(h4, make_signals(h4, enter_long=[0], exit_long=[11]), costs)
        self.assertEqual(t.loc[0, "swap_charges"], 4)
        self.assertAlmostEqual(t.loc[0, "net_r"], -4.0 / STOP)

    def test_weekend_has_no_rollover(self):
        costs = Costs(**{**ZERO_COSTS.__dict__, "swap_long_points": -100})
        n = rollover_charges(pd.Timestamp("2024-01-06 00:00", tz="UTC"), pd.Timestamp("2024-01-07 23:00", tz="UTC"), costs)
        self.assertEqual(n, 0)

    def test_open_position_closed_at_end(self):
        h4 = make_bars([100, 100, 104], closes=[100, 100, 104])
        t = run(h4, make_signals(h4, enter_long=[0]))
        self.assertEqual(t.loc[0, "exit_reason"], "end_of_data")
        self.assertAlmostEqual(t.loc[0, "net_r"], 0.4)


class CostsTest(unittest.TestCase):
    INFO = {"point": 0.01, "swap_mode": 1, "swap_long": -20.0, "swap_short": 5.0, "swap_rollover3days": 3}

    def test_points_mode(self):
        c = build_costs("XAUUSD", self.INFO, BT)
        self.assertEqual((c.swap_long_points, c.swap_short_points), (-20.0, 5.0))

    def test_unsupported_swap_mode_fails_loudly(self):
        with self.assertRaises(NotImplementedError):
            build_costs("XAUUSD", {**self.INFO, "swap_mode": 4}, BT)

    def test_stress_scales_all_costs(self):
        c = build_costs("XAUUSD", self.INFO, BT).stressed(2)
        self.assertEqual(c.spread_multiplier, 2)
        self.assertEqual(c.swap_multiplier, 2)


class MetricsTest(unittest.TestCase):
    def test_profit_factor_and_drawdown(self):
        trades = pd.DataFrame(
            {
                "net_r": [2.0, -1.0, -1.0, 3.0], "gross_r": [2.1, -0.9, -0.9, 3.1], "cost_r": 0.1,
                "bars_held": 5, "exit_reason": ["signal", "stop", "stop", "signal"],
            }
        )
        m = summarize(trades, risk_per_trade_pct=1.0)
        self.assertEqual(m["trades"], 4)
        self.assertAlmostEqual(m["profit_factor"], 2.5)
        self.assertAlmostEqual(m["max_drawdown_r"], 2.0)
        self.assertAlmostEqual(m["expectancy_r"], 0.75)

    def test_empty(self):
        self.assertEqual(summarize(pd.DataFrame(), 1.0), {"trades": 0})


class ProtocolTest(unittest.TestCase):
    def test_vary_integer_moves_at_least_one(self):
        self.assertEqual(sorted(protocol.vary(2, 25)), [1, 3])
        self.assertEqual(sorted(protocol.vary(20, 25)), [15, 25])

    def test_vary_float(self):
        self.assertEqual([round(v, 3) for v in protocol.vary(2.5, 20)], [2.0, 3.0])

    def test_blackout_windows_none_when_file_missing(self):
        self.assertIsNone(protocol.load_blackout_windows(Path("no_such_events.json"), {}))

    def test_blackout_windows_only_high_impact(self):
        events_cfg = {"calendar": {"blackout_before_hours": 4, "blackout_after_hours": 4, "blackout_impacts": ["high"]}}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "events.json"
            path.write_text(json.dumps([
                {"name": "CPI", "impact": "high", "time_utc": "2024-01-11T13:30:00+00:00"},
                {"name": "GDP", "impact": "medium", "time_utc": "2024-01-25T13:30:00+00:00"},
            ]))
            windows = protocol.load_blackout_windows(path, events_cfg)
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0][1] - windows[0][0], pd.Timedelta(hours=8))

    def test_holdout_log_records_previous_runs(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(protocol, "_holdout_log_path", return_value=Path(d) / "log.json"):
                first = protocol.record_holdout_run(BT, "s", "XAUUSD", "h1", {"trades": 5, "profit_factor": 1.1})
                second = protocol.record_holdout_run(BT, "s", "XAUUSD", "h2", {"trades": 6, "profit_factor": 1.3})
        self.assertEqual(len(first), 0)
        self.assertEqual(len(second), 1)

    def _report(self, **overrides):
        base = {
            "in_sample": {"trades": 80, "profit_factor": 1.5, "max_drawdown_pct": 10},
            "consistency": [{"net_r": 1}, {"net_r": 2}, {"net_r": -1}, {"net_r": 3}, {"net_r": 1}],
            "stress": {"profit_factor": 1.2},
            "sensitivity": {"positive_share": 0.8},
            "assumptions": {"news_blackout_applied": True},
            "controls": {"EURUSD": {"profit_factor": 1.1}},
            "holdout": {"run": False},
        }
        base.update(overrides)
        return base

    def test_judge_pending_until_holdout_run(self):
        v = protocol.judge(self._report(), BT, MAX_DD)
        self.assertEqual(v["status"], protocol.STATUS_PENDING)

    def test_judge_fails_without_news_blackout(self):
        v = protocol.judge(self._report(assumptions={"news_blackout_applied": False}), BT, MAX_DD)
        self.assertEqual(v["status"], protocol.STATUS_FAIL)
        self.assertTrue(any("blackout" in f for f in v["fails"]))

    def test_judge_fails_on_cost_stress(self):
        v = protocol.judge(self._report(stress={"profit_factor": 0.8}), BT, MAX_DD)
        self.assertEqual(v["status"], protocol.STATUS_FAIL)

    def test_judge_control_failure_is_warning_only(self):
        v = protocol.judge(self._report(controls={"EURUSD": {"profit_factor": 0.7}}), BT, MAX_DD)
        self.assertEqual(v["status"], protocol.STATUS_PENDING)
        self.assertEqual(len(v["warnings"]), 1)

    def test_judge_pass_needs_holdout_ok(self):
        ok = {"run": True, "metrics": {"trades": 15, "profit_factor": 1.3}, "previous_runs": []}
        bad = {"run": True, "metrics": {"trades": 15, "profit_factor": 0.8}, "previous_runs": []}
        self.assertEqual(protocol.judge(self._report(holdout=ok), BT, MAX_DD)["status"], protocol.STATUS_PASS)
        self.assertEqual(protocol.judge(self._report(holdout=bad), BT, MAX_DD)["status"], protocol.STATUS_FAIL)


class EndToEndTest(unittest.TestCase):
    """合成データで evaluate_frames を最後まで通す（数値の良し悪しは見ない。配線の確認）。"""

    def setUp(self):
        from tools.strategy.loader import load_params, load_strategy

        rng = np.random.default_rng(7)
        close = 1000 + np.cumsum(2.0 + rng.normal(0, 0.5, 900))
        self.d1 = pd.DataFrame(
            {"time": pd.date_range("2022-01-03", periods=900, freq="D", tz="UTC"),
             "open": close, "high": close + 1, "low": close - 1, "close": close}
        )
        h_close = 1500 + np.cumsum(rng.normal(0.3, 2.0, 1499))
        self.h4 = pd.DataFrame(
            {"time": pd.date_range(self.d1["time"].iloc[500], periods=1499, freq="4h", tz="UTC"),
             "open": h_close, "high": h_close + 1, "low": h_close - 1, "close": h_close, "spread": 20}
        )
        self.info = {"point": 0.01, "swap_mode": 1, "swap_long": -20.0, "swap_short": 5.0, "swap_rollover3days": 3}
        self.module, self.params = load_strategy("donchian_trend"), load_params("donchian_trend")

    def evaluate(self, windows, run_holdout=False, log=None):
        with mock.patch.object(protocol, "_holdout_log_path", return_value=log or Path("unused.json")):
            return protocol.evaluate_frames(
                "donchian_trend", self.module, self.params, "XAUUSD", self.d1, self.h4, self.info,
                windows, BT, {"EURUSD": (self.d1, self.h4, self.info)}, run_holdout,
            )

    def test_report_structure_and_verdict(self):
        report, trades = self.evaluate(windows=[])
        for key in ("in_sample", "consistency", "stress", "sensitivity", "controls", "holdout", "verdict"):
            self.assertIn(key, report)
        self.assertIn("entry_reason", trades.columns)
        self.assertIn(report["verdict"]["status"], (protocol.STATUS_FAIL, protocol.STATUS_PENDING))
        self.assertFalse(report["holdout"]["run"])

    def test_missing_events_blocks_pass(self):
        report, _ = self.evaluate(windows=None)
        self.assertFalse(report["assumptions"]["news_blackout_applied"])
        self.assertEqual(report["verdict"]["status"], protocol.STATUS_FAIL)

    def test_holdout_runs_only_when_asked_and_is_logged(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log.json"
            report, _ = self.evaluate(windows=[], run_holdout=True, log=log)
            self.assertTrue(report["holdout"]["run"])
            self.assertEqual(len(json.loads(log.read_text())), 1)

    def test_lookahead_strategy_is_rejected(self):
        module = mock.Mock()

        def cheat(d1, h4, params):
            out = self.module.generate_signals(d1, h4, params)
            out["enter_long"] = (h4["close"].shift(-1) > h4["close"]).fillna(False).astype(bool)
            out["stop_distance"] = 1.0
            out["entry_reason"] = "cheat"
            return out

        module.generate_signals = cheat
        h4 = self.h4.copy()
        h4["close"] = h4["open"] = h4["high"] = h4["low"] = 1000 + np.arange(len(h4), dtype=float)
        with self.assertRaises(ValueError):
            protocol.evaluate_frames("cheat", module, self.params, "XAUUSD", self.d1, h4, self.info, [], BT, {}, False)


class SimConfigTest(unittest.TestCase):
    def test_params_intraday_overrides_global_config(self):
        from tools.backtest.protocol import intraday_masks, sim_config
        from tools.strategy.loader import load_params
        bt_cfg = load_backtest_config()
        times = pd.Series(pd.to_datetime(["2026-03-02 03:00", "2026-03-02 08:00", "2026-03-02 21:00"], utc=True))
        default = sim_config(load_params("smc_fvg"), bt_cfg)["intraday"]
        allday = sim_config(load_params("smc_fvg_allday"), bt_cfg)["intraday"]
        self.assertEqual(default, bt_cfg["intraday"])  # 既存 strategy は config の値のまま
        self.assertEqual(list(intraday_masks(times, None, default)[1]), [True, False, True])  # 07:00 前は flat
        self.assertEqual(list(intraday_masks(times, None, allday)[1]), [False, False, True])  # allday は 03:00 も flat でない


if __name__ == "__main__":
    unittest.main()
