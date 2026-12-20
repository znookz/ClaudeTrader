import unittest

import numpy as np
import pandas as pd

from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy

PARAMS = load_params("orb_gold")
MODULE = load_strategy("orb_gold")
BASE = 105.0


def day_frame(utc_date: str, overrides: dict, drop: tuple = ()) -> pd.DataFrame:
    """UTC 1 日分の M15。基準値は 105（レンジの内側）で、現地時刻 -> (high, low, close) で一部を上書きする。"""
    times = pd.date_range(f"{utc_date} 00:00", periods=96, freq="15min", tz="UTC")
    df = pd.DataFrame({"time": times, "open": BASE, "high": BASE + 0.2, "low": BASE - 0.2, "close": BASE, "spread": 10})
    for key, (tz, local_text, high, low, close) in overrides.items():
        target = pd.Timestamp(local_text, tz=tz).tz_convert("UTC")
        i = df.index[df["time"] == target]
        assert len(i) == 1, f"{key}: {target} not in frame"
        df.loc[i[0], ["high", "low", "close", "open"]] = [high, low, close, close]
    return df.drop(index=[df.index[df["time"] == pd.Timestamp(d, tz="UTC")][0] for d in drop]).reset_index(drop=True)


def h1_for(m15: pd.DataFrame) -> pd.DataFrame:
    t = pd.date_range(m15["time"].iloc[0], periods=max(2, len(m15) // 4), freq="1h", tz="UTC")
    return pd.DataFrame({"time": t, "open": BASE, "high": BASE + 1, "low": BASE - 1, "close": BASE})


def london(date, bars, tz="Europe/London"):
    """London の OR（08:00 / 08:15）と、その後の bar を上書きする指定を作る。"""
    ov = {"or1": (tz, f"{date} 08:00", 110.0, 100.0, 105.0), "or2": (tz, f"{date} 08:15", 108.0, 102.0, 105.0)}
    for k, (hhmm, high, low, close) in bars.items():
        ov[k] = (tz, f"{date} {hhmm}", high, low, close)
    return ov


def signals(m15, params=PARAMS):
    sig = MODULE.generate_signals(h1_for(m15), m15, params)
    return sig, validate_signals(sig, m15)


def row_at(sig, ts):
    return sig[sig["time"] == pd.Timestamp(ts, tz="UTC")].iloc[0]


class TriggerTest(unittest.TestCase):
    def test_close_above_range_enters_long_with_midpoint_stop_and_2r_target(self):
        m15 = day_frame("2024-01-10", london("2024-01-10", {"b": ("08:30", 112.0, 109.0, 111.0)}))
        sig, errors = signals(m15)
        self.assertEqual(errors, [])
        r = row_at(sig, "2024-01-10 08:30")
        self.assertTrue(r["enter_long"] and not r["enter_short"])
        self.assertAlmostEqual(r["stop_price"], 105.0)         # 110 - 0.5 x (110 - 100)
        self.assertAlmostEqual(r["stop_distance"], 6.0)        # 111 - 105
        self.assertAlmostEqual(r["take_profit_distance"], 12.0)
        self.assertEqual(r["entry_type"], "market")
        self.assertIn("ORB London", r["entry_reason"])

    def test_close_below_range_enters_short(self):
        m15 = day_frame("2024-01-10", london("2024-01-10", {"b": ("08:30", 101.0, 98.0, 99.0)}))
        r = row_at(signals(m15)[0], "2024-01-10 08:30")
        self.assertTrue(r["enter_short"] and not r["enter_long"])
        self.assertAlmostEqual(r["stop_price"], 105.0)         # 100 + 0.5 x 10
        self.assertAlmostEqual(r["stop_distance"], 6.0)        # 105 - 99

    def test_a_wick_beyond_the_range_is_not_a_trigger(self):
        m15 = day_frame("2024-01-10", london("2024-01-10", {"b": ("08:30", 115.0, 104.0, 109.0)}))
        sig, _ = signals(m15)
        self.assertFalse(sig[sig["time"].dt.hour < 11]["enter_long"].any())

    def test_only_the_first_break_of_the_session_is_traded(self):
        m15 = day_frame("2024-01-10", london("2024-01-10", {"b": ("08:30", 112.0, 109.0, 111.0), "c": ("08:45", 99.0, 97.0, 98.0)}))
        sig, _ = signals(m15)
        self.assertEqual(int(sig["enter_long"].sum() + sig["enter_short"].sum()), 1)
        self.assertTrue(row_at(sig, "2024-01-10 08:30")["enter_long"])

    def test_entry_deadline_uses_the_bar_close(self):
        # 10:45 の bar は 11:00 に閉じる = 期限内。11:00 の bar は期限後
        ok = day_frame("2024-01-10", london("2024-01-10", {"b": ("10:45", 112.0, 109.0, 111.0)}))
        late = day_frame("2024-01-10", london("2024-01-10", {"b": ("11:00", 112.0, 109.0, 111.0)}))
        self.assertTrue(signals(ok)[0]["enter_long"].any())
        self.assertFalse(signals(late)[0]["enter_long"].any())

    def test_incomplete_opening_range_means_no_trade(self):
        m15 = day_frame("2024-01-10", london("2024-01-10", {"b": ("08:30", 112.0, 109.0, 111.0)}), drop=("2024-01-10 08:15",))
        sig, _ = signals(m15)
        self.assertFalse(sig["enter_long"].any() or sig["enter_short"].any())

    def test_exit_flag_on_the_exit_bar_only(self):
        m15 = day_frame("2024-01-10", london("2024-01-10", {"b": ("08:30", 112.0, 109.0, 111.0)}))
        sig, _ = signals(m15)
        exits = sig.loc[sig["exit_long"], "time"].dt.strftime("%H:%M").tolist()
        self.assertIn("12:30", exits)          # London 12:30
        self.assertIn("18:00", exits)          # New York 13:00 ET = 18:00 UTC（冬）
        self.assertTrue(sig["exit_long"].equals(sig["exit_short"]))

    def test_stop_fraction_and_rr_parameters(self):
        m15 = day_frame("2024-01-10", london("2024-01-10", {"b": ("08:30", 112.0, 109.0, 111.0)}))
        wide = {**PARAMS, "stop_fraction": 1.0, "rr": 3.0}
        r = row_at(signals(m15, wide)[0], "2024-01-10 08:30")
        self.assertAlmostEqual(r["stop_price"], 100.0)         # 反対側
        self.assertAlmostEqual(r["stop_distance"], 11.0)
        self.assertAlmostEqual(r["take_profit_distance"], 33.0)


class SessionClockTest(unittest.TestCase):
    def test_daylight_saving_shifts_the_utc_time_not_the_local_time(self):
        winter = day_frame("2024-01-10", london("2024-01-10", {"b": ("08:30", 112.0, 109.0, 111.0)}))
        summer = day_frame("2024-07-10", london("2024-07-10", {"b": ("08:30", 112.0, 109.0, 111.0)}))
        self.assertTrue(row_at(signals(winter)[0], "2024-01-10 08:30")["enter_long"])      # GMT: 08:30 UTC
        self.assertTrue(row_at(signals(summer)[0], "2024-07-10 07:30")["enter_long"])      # BST: 07:30 UTC

    def test_new_york_session_uses_new_york_time(self):
        def ny(date):
            tz = "America/New_York"
            return {"or1": (tz, f"{date} 08:30", 110.0, 100.0, 105.0), "or2": (tz, f"{date} 08:45", 108.0, 102.0, 105.0),
                    "b": (tz, f"{date} 09:00", 112.0, 109.0, 111.0)}
        winter, summer = day_frame("2024-01-10", ny("2024-01-10")), day_frame("2024-07-10", ny("2024-07-10"))
        r_w, r_s = row_at(signals(winter)[0], "2024-01-10 14:00"), row_at(signals(summer)[0], "2024-07-10 13:00")
        self.assertTrue(r_w["enter_long"] and r_s["enter_long"])
        self.assertIn("ORB New York", r_w["entry_reason"])

    def test_both_sessions_can_trade_the_same_day(self):
        ov = london("2024-01-10", {"b": ("08:30", 112.0, 109.0, 111.0)})
        tz = "America/New_York"
        ov.update({"n1": (tz, "2024-01-10 08:30", 110.0, 100.0, 105.0), "n2": (tz, "2024-01-10 08:45", 108.0, 102.0, 105.0),
                   "n3": (tz, "2024-01-10 09:00", 99.0, 97.0, 98.0)})
        sig, errors = signals(day_frame("2024-01-10", ov))
        self.assertEqual(errors, [])
        self.assertEqual((int(sig["enter_long"].sum()), int(sig["enter_short"].sum())), (1, 1))


class ContractAndLookaheadTest(unittest.TestCase):
    def random_frame(self, days=40, seed=2):
        rng = np.random.default_rng(seed)
        n = days * 96
        close = 2000 + np.cumsum(rng.normal(0, 0.8, n))
        open_ = np.concatenate([[close[0]], close[:-1]])
        return pd.DataFrame({
            "time": pd.date_range("2024-01-02", periods=n, freq="15min", tz="UTC"), "open": open_,
            "high": np.maximum(open_, close) + np.abs(rng.normal(0, 0.3, n)),
            "low": np.minimum(open_, close) - np.abs(rng.normal(0, 0.3, n)), "close": close, "spread": 20,
        })

    def test_random_data_gives_valid_signals_with_both_sides(self):
        m15 = self.random_frame()
        sig, errors = signals(m15)
        self.assertEqual(errors, [])
        self.assertGreater(int(sig["enter_long"].sum()), 0)
        self.assertGreater(int(sig["enter_short"].sum()), 0)
        entries = sig[sig["enter_long"] | sig["enter_short"]]
        self.assertTrue((entries["stop_distance"] > 0).all())
        np.testing.assert_allclose(entries["take_profit_distance"], PARAMS["rr"] * entries["stop_distance"])
        self.assertLessEqual(len(entries), 2 * m15["time"].dt.normalize().nunique())  # 1 日 2 セッション x 1 回まで

    def test_no_lookahead(self):
        m15 = self.random_frame(days=60, seed=5)
        problems = check_no_lookahead(MODULE.generate_signals, h1_for(m15), m15, PARAMS, 1.0, 0.25)
        self.assertEqual(problems, [])

    def test_params_override_timeframes_and_inject_intraday(self):
        self.assertEqual((PARAMS["timeframes"]["direction"], PARAMS["timeframes"]["signal"]), ("H1", "M15"))
        self.assertEqual([s["name"] for s in PARAMS["sessions"]], ["London", "New York"])
        self.assertIn("flat_time_utc", PARAMS["intraday"])


if __name__ == "__main__":
    unittest.main()
