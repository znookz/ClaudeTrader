import unittest
from unittest import mock

import numpy as np
import pandas as pd

from tests.test_backtest_tools import BT, ZERO_COSTS, make_bars, make_signals
from tools.analysis.indicators import rsi
from tools.backtest import protocol
from tools.backtest.engine import run_backtest
from tools.data.config import load_market_config
from tools.risk.config import load_risk_config
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy
from tools.strategy.session import minutes_of_day, parse_hhmm

BT_INFO = {"point": 0.01, "swap_mode": 1, "swap_long": -20.0, "swap_short": 5.0, "swap_rollover3days": 3,
           "volume_min": 0.01, "trade_tick_value": 1.0, "trade_tick_size": 0.01}


def signals_with(h4, enter_long=(), enter_short=(), **columns):
    """make_signals に任意列（entry_type など）を足す。"""
    stop = columns.pop("stop_distance", 10.0)
    sig = make_signals(h4, enter_long=enter_long, enter_short=enter_short, stop=stop)
    n = len(h4)
    defaults = {"entry_type": "market", "entry_price": np.nan, "entry_expiry_bars": 1.0,
                "take_profit_distance": np.nan, "stop_price": np.nan}
    for name, default in defaults.items():
        sig[name] = columns.get(name, default) if np.ndim(columns.get(name, default)) else np.full(n, columns.get(name, default), dtype=object if name == "entry_type" else float)
    return sig


def run(h4, signals, **kw):
    return run_backtest(h4, signals, ZERO_COSTS, np.zeros(len(h4), bool), **kw)


class StopEntryTest(unittest.TestCase):
    def test_buy_stop_fills_when_level_is_reached(self):
        h4 = make_bars([100] * 6, highs=[100, 101, 104, 104, 104, 104], lows=[100] * 6)
        sig = signals_with(h4, enter_long=[0], entry_type="stop", entry_price=103.0, entry_expiry_bars=3.0, stop_price=98.0, stop_distance=5.0)
        t = run(h4, sig)
        self.assertEqual(len(t), 1)
        self.assertEqual(t.loc[0, "entry_price"], 103.0)
        self.assertEqual(t.loc[0, "stop_distance"], 5.0)  # 103 - 98
        self.assertEqual(t.loc[0, "entry_time"], h4["time"].iloc[2])
        self.assertEqual(t.loc[0, "exit_reason"], "end_of_data")

    def test_buy_stop_gap_fills_at_open(self):
        h4 = make_bars([100, 100, 105, 105], highs=[100, 100, 106, 106], lows=[100, 100, 105, 105])
        sig = signals_with(h4, enter_long=[0], entry_type="stop", entry_price=103.0, entry_expiry_bars=3.0, stop_price=98.0, stop_distance=5.0)
        self.assertEqual(run(h4, sig).loc[0, "entry_price"], 105.0)

    def test_pending_order_expires(self):
        h4 = make_bars([100] * 6, highs=[100, 100, 100, 100, 110, 110])
        sig = signals_with(h4, enter_long=[0], entry_type="stop", entry_price=103.0, entry_expiry_bars=2.0, stop_price=98.0, stop_distance=5.0)
        self.assertEqual(len(run(h4, sig)), 0)  # 有効は bar 1〜2。bar 4 で触れても約定しない

    def test_sell_stop_and_target_mirror(self):
        h4 = make_bars([100, 100, 100, 100, 100], highs=[100] * 5, lows=[100, 100, 96, 86, 86])
        sig = signals_with(h4, enter_short=[0], entry_type="stop", entry_price=97.0, entry_expiry_bars=3.0,
                           stop_price=102.0, stop_distance=5.0, take_profit_distance=10.0)
        t = run(h4, sig)
        self.assertEqual(t.loc[0, "entry_price"], 97.0)
        self.assertEqual(t.loc[0, "exit_reason"], "target")
        self.assertAlmostEqual(t.loc[0, "net_r"], 2.0)  # (97 - 87) / 5

    def test_blocked_bar_cancels_pending_stop(self):
        h4 = make_bars([100] * 5, highs=[100, 100, 104, 104, 104])
        sig = signals_with(h4, enter_long=[0], entry_type="stop", entry_price=103.0, entry_expiry_bars=3.0, stop_price=98.0, stop_distance=5.0)
        blocked = np.array([False, True, False, False, False])
        self.assertEqual(len(run_backtest(h4, sig, ZERO_COSTS, blocked)), 0)


class LimitEntryTest(unittest.TestCase):
    def test_limit_needs_penetration_not_just_touch(self):
        # spread 1.0, 突き抜け 0.5 x spread: ask の安値 (low + 1.0) が 96.5 以下で約定
        lows = [100, 96.5, 95.5, 100, 100]
        h4 = make_bars([100] * 5, highs=[100] * 5, lows=lows, spread=100)
        sig = signals_with(h4, enter_long=[0], entry_type="limit", entry_price=97.5, entry_expiry_bars=3.0, stop_price=90.0, stop_distance=7.5)
        t = run(h4, sig, limit_penetration_spread_multiple=0.5)
        self.assertEqual(t.loc[0, "entry_time"], h4["time"].iloc[2])
        self.assertEqual(t.loc[0, "entry_price"], 97.5)

    def test_no_target_on_the_limit_fill_bar(self):
        # 約定した bar 自身に高値が TP を超えていても、先に上がってから戻った可能性があるので利確しない
        h4 = make_bars([100, 100, 100, 100], highs=[100, 120, 120, 120], lows=[100, 96, 96, 96])
        sig = signals_with(h4, enter_long=[0], entry_type="limit", entry_price=97.0, entry_expiry_bars=2.0,
                           stop_price=90.0, stop_distance=7.0, take_profit_distance=10.0)
        t = run(h4, sig)
        self.assertEqual(t.loc[0, "exit_time"], h4["time"].iloc[2])  # 次の bar で利確
        self.assertEqual(t.loc[0, "exit_reason"], "target")


class TargetAndStopTest(unittest.TestCase):
    def test_market_entry_with_target(self):
        h4 = make_bars([100, 100, 100, 100], highs=[100, 100, 112, 112], lows=[100, 100, 100, 100])
        sig = signals_with(h4, enter_long=[0], take_profit_distance=10.0, stop_distance=5.0)
        t = run(h4, sig)
        self.assertEqual(t.loc[0, "exit_reason"], "target")
        self.assertAlmostEqual(t.loc[0, "net_r"], 2.0)

    def test_stop_wins_when_stop_and_target_in_same_bar(self):
        h4 = make_bars([100, 100, 100], highs=[100, 100, 115], lows=[100, 100, 90])
        sig = signals_with(h4, enter_long=[0], take_profit_distance=10.0, stop_distance=5.0)
        self.assertEqual(run(h4, sig).loc[0, "exit_reason"], "stop")

    def test_gap_beyond_target_fills_at_open(self):
        h4 = make_bars([100, 100, 115, 115], highs=[100, 100, 116, 116], lows=[100, 100, 115, 115])
        sig = signals_with(h4, enter_long=[0], take_profit_distance=10.0, stop_distance=5.0)
        self.assertAlmostEqual(run(h4, sig).loc[0, "net_r"], 3.0)

    def test_absolute_stop_price_overrides_distance(self):
        h4 = make_bars([100, 100, 100, 100], lows=[100, 100, 95, 95])
        sig = signals_with(h4, enter_long=[0], stop_price=96.0, stop_distance=5.0)
        t = run(h4, sig)
        self.assertEqual(t.loc[0, "exit_reason"], "stop")
        self.assertEqual(t.loc[0, "stop_distance"], 4.0)  # 実際のリスク = 100 - 96
        self.assertAlmostEqual(t.loc[0, "net_r"], -1.0)

    def test_stop_on_wrong_side_is_skipped_and_counted(self):
        h4 = make_bars([100] * 4)
        sig = signals_with(h4, enter_long=[0], stop_price=101.0, stop_distance=5.0)
        t = run(h4, sig)
        self.assertEqual(len(t), 0)
        self.assertEqual(t.attrs["skipped_stop_side"], 1)


class FlatAndFeasibilityTest(unittest.TestCase):
    def test_flat_bar_closes_at_open_and_cancels_pending(self):
        h4 = make_bars([100, 100, 105, 106, 106])
        flat = np.array([False, False, False, True, False])
        sig = signals_with(h4, enter_long=[0])
        t = run(h4, sig, flat=flat)
        self.assertEqual(t.loc[0, "exit_reason"], "flat")
        self.assertEqual(t.loc[0, "exit_price"], 106.0)

        sig2 = signals_with(h4, enter_long=[2])  # bar 3 が flat なので約定しない
        self.assertEqual(len(run(h4, sig2, flat=flat)), 0)

    def test_signal_too_wide_for_min_lot_is_skipped_and_counted(self):
        h4 = make_bars([100] * 5)
        sig = signals_with(h4, enter_long=[0, 2], stop_distance=20.0)
        t = run(h4, sig, max_stop_distance=10.0)
        self.assertEqual(len(t), 0)
        self.assertEqual(t.attrs["skipped_min_lot"], 2)


class ContractTest(unittest.TestCase):
    def test_valid_optional_columns(self):
        h4 = make_bars([100] * 4)
        sig = signals_with(h4, enter_long=[0], entry_type="stop", entry_price=103.0, entry_expiry_bars=2.0, stop_price=98.0, stop_distance=5.0)
        self.assertEqual(validate_signals(sig, h4), [])

    def test_bad_entry_type_and_missing_price(self):
        h4 = make_bars([100] * 4)
        bad_type = signals_with(h4, enter_long=[0], entry_type="iceberg")
        self.assertTrue(any("entry_type" in e for e in validate_signals(bad_type, h4)))
        no_price = signals_with(h4, enter_long=[0], entry_type="stop", entry_expiry_bars=2.0)
        self.assertTrue(any("entry_price" in e for e in validate_signals(no_price, h4)))

    def test_nonpositive_take_profit_rejected(self):
        h4 = make_bars([100] * 4)
        sig = signals_with(h4, enter_long=[0], take_profit_distance=-1.0)
        self.assertTrue(any("take_profit" in e for e in validate_signals(sig, h4)))


MARKET = load_market_config()
H1_HOURS, M15_HOURS = MARKET["timeframe_hours"]["H1"], MARKET["timeframe_hours"]["M15"]


def pullback_frames(drift_h1=0.5, n_h1=1800, n_m15=6000, seed=3):
    rng = np.random.default_rng(seed)
    c1 = 2000 + np.cumsum(drift_h1 + rng.normal(0, 1.0, n_h1))
    h1 = pd.DataFrame({"time": pd.date_range("2024-01-01", periods=n_h1, freq="1h", tz="UTC"),
                       "open": c1, "high": c1 + 1, "low": c1 - 1, "close": c1})
    start = h1["time"].iloc[300]
    close = 2100 + np.cumsum(np.sign(drift_h1) * 0.05 + rng.normal(0, 0.8, n_m15))
    open_ = np.concatenate([[close[0]], close[:-1]])
    m15 = pd.DataFrame({
        "time": pd.date_range(start, periods=n_m15, freq="15min", tz="UTC"), "open": open_,
        "high": np.maximum(open_, close) + np.abs(rng.normal(0, 0.3, n_m15)),
        "low": np.minimum(open_, close) - np.abs(rng.normal(0, 0.3, n_m15)), "close": close, "spread": 20,
    })
    return h1, m15


class PullbackStrategyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h1_up, cls.m15_up = pullback_frames(0.5)
        cls.h1_dn, cls.m15_dn = pullback_frames(-0.5)
        cls.variants = {m: (load_strategy(f"ema_pullback_{m}"), load_params(f"ema_pullback_{m}")) for m in ("stop", "market", "limit")}

    def signals(self, method, up=True):
        module, params = self.variants[method]
        h1, m15 = (self.h1_up, self.m15_up) if up else (self.h1_dn, self.m15_dn)
        return module.generate_signals(h1, m15, params), m15

    def test_params_override_timeframes_and_inject_intraday(self):
        params = self.variants["stop"][1]
        self.assertEqual((params["timeframes"]["direction"], params["timeframes"]["signal"]), ("H1", "M15"))
        self.assertIn("session_start_utc", params["intraday"])
        self.assertNotIn("intraday", load_params("donchian_trend"))

    def test_signals_exist_satisfy_contract_and_follow_h1_direction(self):
        for method in self.variants:
            sig, m15 = self.signals(method)
            self.assertEqual(validate_signals(sig, m15), [], method)
            self.assertTrue(sig["enter_long"].sum() > 0, method)
            self.assertFalse(sig["enter_short"].any(), method)
            sig_dn, m15_dn = self.signals(method, up=False)
            self.assertTrue(sig_dn["enter_short"].sum() > 0, method)
            self.assertFalse(sig_dn["enter_long"].any(), method)

    def test_entries_only_inside_the_session(self):
        sig, m15 = self.signals("stop")
        session = self.variants["stop"][1]["intraday"]
        close_minute = minutes_of_day(m15["time"] + pd.Timedelta(minutes=15))[sig["enter_long"]]
        self.assertTrue(((close_minute >= parse_hhmm(session["session_start_utc"])) & (close_minute <= parse_hhmm(session["last_entry_utc"]))).all())

    def test_stop_and_target_geometry_for_each_entry_method(self):
        for method in self.variants:
            sig, m15 = self.signals(method)
            rows = sig[sig["enter_long"]]
            self.assertTrue((rows["stop_price"] < rows["stop_distance"] + rows["stop_price"]).all())
            rr = self.variants[method][1]["min_rr"]
            np.testing.assert_allclose(rows["take_profit_distance"], rr * rows["stop_distance"])
            if method == "stop":
                self.assertTrue((rows["entry_price"].to_numpy() > m15.loc[rows.index, "high"].to_numpy()).all())
                np.testing.assert_allclose(rows["entry_price"] - rows["stop_price"], rows["stop_distance"])
            elif method == "limit":
                self.assertTrue((rows["entry_price"].to_numpy() < m15.loc[rows.index, "high"].to_numpy()).all())
            else:
                self.assertTrue(rows["entry_price"].isna().all())
            self.assertTrue(rows["entry_reason"].str.contains("H1 ขาขึ้น").all())

    def test_no_lookahead_for_every_variant(self):
        for method, (module, params) in self.variants.items():
            problems = check_no_lookahead(module.generate_signals, self.h1_up, self.m15_up, params, H1_HOURS, M15_HOURS)
            self.assertEqual(problems, [], method)

    def test_rsi_helper(self):
        rising = pd.Series(np.arange(1, 60, dtype=float))
        self.assertGreater(float(rsi(rising, 14).iloc[-1]), 99)
        zigzag = pd.Series([100.0, 101.0] * 40)
        self.assertTrue(40 < float(rsi(zigzag, 14).iloc[-1]) < 70)

    def test_flat_h1_gives_no_signals(self):
        # 値動きのない H1 は EMA20 = EMA50 = 終値で、「終値 > EMA50」が成り立たない（トレンドなし）
        h1, m15 = pullback_frames(0.0, seed=5)
        h1["close"] = 2000.0
        h1["open"], h1["high"], h1["low"] = 2000.0, 2001.0, 1999.0
        module, params = self.variants["stop"]
        sig = module.generate_signals(h1, m15, params)
        self.assertFalse(sig["enter_long"].any() or sig["enter_short"].any())


class IntradayProtocolTest(unittest.TestCase):
    ICFG = BT["intraday"]

    def test_masks_flat_outside_session_and_around_news(self):
        times = pd.Series(pd.date_range("2024-03-06 00:00", periods=96, freq="15min", tz="UTC"))
        event = pd.Timestamp("2024-03-06 13:30", tz="UTC")
        blocked, flat = protocol.intraday_masks(times, [event], self.ICFG)
        at = lambda hhmm: int(np.flatnonzero(times.dt.strftime("%H:%M") == hhmm)[0])
        self.assertTrue(flat[at("20:45")] and flat[at("06:45")])        # 時間外
        self.assertFalse(flat[at("10:00")])                              # 取引時間内
        self.assertTrue(flat[at("13:15")] and not flat[at("13:30")])     # 指標 15 分前に撤退
        self.assertTrue(blocked[at("13:00")] and blocked[at("14:30")])   # 30 分前〜60 分後は新規なし
        self.assertFalse(blocked[at("12:15")] or blocked[at("14:45")])

    def test_masks_without_calendar_still_flat_at_session_end(self):
        times = pd.Series(pd.date_range("2024-03-06 00:00", periods=96, freq="15min", tz="UTC"))
        blocked, flat = protocol.intraday_masks(times, None, self.ICFG)
        self.assertFalse(blocked.any())
        self.assertTrue(flat.any())

    def test_max_stop_distance_matches_risk_manager_math(self):
        risk = load_risk_config()
        info = {"volume_min": 0.01, "trade_tick_value": 0.1, "trade_tick_size": 0.001}
        spread = 0.16
        expected = risk["account"]["starting_balance"] * risk["limits"]["risk_per_trade_pct"] / 100 / (0.01 * 0.1 / 0.001) - spread
        self.assertAlmostEqual(protocol.max_stop_distance(info, spread, risk), expected)

    def test_swing_profile_has_no_flat_or_stop_cap(self):
        h4 = make_bars([100] * 10)
        sim = protocol.make_sim(h4, BT_INFO, None, None, BT, load_risk_config(), intraday=False)
        self.assertIsNone(sim.flat)
        self.assertIsNone(sim.max_stop)


class IntradayEndToEndTest(unittest.TestCase):
    def test_report_has_executability_and_news_flag(self):
        h1, m15 = pullback_frames(0.5, n_h1=1500, n_m15=4000)
        module, params = load_strategy("ema_pullback_stop"), load_params("ema_pullback_stop")
        info = {"point": 0.001, "swap_mode": 1, "swap_long": -468.0, "swap_short": 0.0, "swap_rollover3days": 3,
                "volume_min": 0.01, "trade_tick_value": 0.1, "trade_tick_size": 0.001}
        with mock.patch.object(protocol, "_holdout_log_path"):
            report, trades = protocol.evaluate_frames(
                "ema_pullback_stop", module, params, "XAUUSDm", h1, m15, info, None, BT, {}, False, event_times=[],
            )
        self.assertTrue(report["assumptions"]["news_blackout_applied"])
        self.assertEqual(report["assumptions"]["profile"], "intraday")
        self.assertIn("signals_skipped_min_lot_in_sample", report["executability"])
        self.assertEqual(report["executability"]["trades_in_sample"], len(trades))
        self.assertIn("verdict", report)

    def test_missing_calendar_fails_closed_for_intraday(self):
        h1, m15 = pullback_frames(0.5, n_h1=1500, n_m15=4000)
        module, params = load_strategy("ema_pullback_market"), load_params("ema_pullback_market")
        info = {"point": 0.001, "swap_mode": 0, "volume_min": 0.01, "trade_tick_value": 0.1, "trade_tick_size": 0.001}
        report, _ = protocol.evaluate_frames("ema_pullback_market", module, params, "XAUUSDm", h1, m15, info, None, BT, {}, False, event_times=None)
        self.assertFalse(report["assumptions"]["news_blackout_applied"])
        self.assertEqual(report["verdict"]["status"], protocol.STATUS_FAIL)


if __name__ == "__main__":
    unittest.main()
