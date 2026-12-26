import unittest

import numpy as np
import pandas as pd

from backtests.winrate_lab.target import assess, broken_probability, month_paths
from tests.test_winrate import HOURS, params, walk
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_strategy
from tools.strategy.winrate import ny_clock

CASES = {"btc_trend": ("H1", 60), "trend_multi": ("H1", 90), "index_noise_breakout": ("M15", 14), "london_break": ("M15", 14), "gold_night": ("H1", 12), "turn_of_month": ("H1", 50)}
TARGET = {"capital_usd": 1000, "monthly_goal_usd": 100, "paths": 4000, "horizon_months": 12, "broken_equity_share": 0.5, "max_broken_probability": 0.1, "min_positive_month_share": 0.6}


def setup(name):
    freq, weeks = CASES[name]
    bars, p = walk(freq, weeks, seed=2), params(name)
    return bars, p, load_strategy(name).generate_signals(bars, bars, p)


def ny(bars):
    return bars["time"].dt.tz_convert("America/New_York")


class MonthlyStrategies(unittest.TestCase):
    def test_contract_and_no_lookahead(self):
        for name, (freq, _) in CASES.items():
            with self.subTest(name):
                bars, p, sig = setup(name)
                self.assertEqual(validate_signals(sig, bars), [])
                self.assertGreater(int((sig["enter_long"] | sig["enter_short"]).sum()), 3)
                entry = sig["enter_long"] | sig["enter_short"]
                self.assertTrue(sig.loc[entry, "eligible"].all())
                # จุดตัดกลางวันด้วย ไม่ใช่เฉพาะสามจุดมาตรฐาน
                cuts = (0.5, 0.613, 0.7, 0.777, 0.9, 0.953)
                self.assertEqual(check_no_lookahead(load_strategy(name).generate_signals, bars, bars, p, HOURS[freq], HOURS[freq], cuts), [])

    def test_btc_trend_matches_a_plain_loop(self):
        bars, p, sig = setup("btc_trend")
        _, day = ny_clock(bars["time"])
        days = sorted(day.unique())
        high, low, close = (bars.groupby(day)[c].agg(f) for c, f in (("high", "max"), ("low", "min"), ("close", "last")))
        expected = {}
        for k in range(p["entry_days"] + 2, len(days)):
            last, before = days[k - 1], days[k - 1 - p["entry_days"]:k - 1]
            expected[days[k]] = 1 if close[last] > high[before].max() else -1 if close[last] < low[before].min() else 0
        got = (sig["enter_long"].astype(int) - sig["enter_short"].astype(int)).groupby(day).sum()
        self.assertEqual({k: int(got[k]) for k in expected}, expected)

    def test_trend_multi_can_reverse_within_the_same_month(self):
        bars, p, sig = setup("trend_multi")
        _, day = ny_clock(bars["time"])
        entry = sig["enter_long"] | sig["enter_short"]
        month = day.dt.to_period("M")
        self.assertLessEqual(int(entry.groupby(month).sum().max()), 2)
        close = bars.groupby(day)["close"].last()
        for row in np.flatnonzero(entry):
            days = close.index[close.index < day[day.dt.to_period("M") == month[row]].min()]
            change = close[days[-1]] / close[days[-1 - p["lookback_days"]]] - 1
            self.assertEqual(bool(sig["enter_long"][row]), change > 0)
        flips = sig["exit_long"] | sig["exit_short"]
        self.assertTrue((flips.groupby(month).sum() <= 1).all())

    def test_noise_band_matches_a_plain_loop(self):
        bars, p, sig = setup("index_noise_breakout")
        t = ny(bars)
        end = t + pd.Timedelta(minutes=15)
        by_day = {}
        for i, (s, e) in enumerate(zip(t, end)):
            if s.day_of_week < 5 and (s.hour, s.minute) >= (9, 30) and (e.hour, e.minute) <= (16, 0) and e.date() == s.date():
                by_day.setdefault(s.date(), {})[(e.hour, e.minute)] = i
        dates, entries = sorted(by_day), 0
        for k in range(20, len(dates)):
            now, start = by_day[dates[k]], bars["open"][by_day[dates[k]][(9, 45)]]
            previous = bars["close"][by_day[dates[k - 1]][(16, 0)]]
            for hour, minute in [(h, m) for h in range(10, 16) for m in (0, 30)]:
                if (hour, minute) > (15, 0):
                    continue
                moves = [abs(bars["close"][by_day[d][(hour, minute)]] / bars["open"][by_day[d][(9, 45)]] - 1) for d in dates[k - p["noise_days"]:k]]
                i = now[(hour, minute)]
                up, down = max(start, previous) * (1 + np.mean(moves)), min(start, previous) * (1 - np.mean(moves))
                self.assertEqual((bool(sig["enter_long"][i]), bool(sig["enter_short"][i])), (bars["close"][i] > up, bars["close"][i] < down))
                entries += sig["enter_long"][i] + sig["enter_short"][i]
        self.assertGreater(entries, 10)
        self.assertTrue((end[sig["enter_long"] | sig["enter_short"]].dt.minute % 30 == 0).all())
        flat = (t.dt.hour == 15) & (t.dt.minute == 30)  # แท่งที่ปิด 15:45 ออกที่ราคาเปิดแท่งถัดไป
        self.assertTrue(sig.loc[flat, "exit_long"].all() and sig.loc[flat, "exit_short"].all())

    def test_london_break_is_the_first_close_outside_the_asian_range(self):
        bars, p, sig = setup("london_break")
        t = ny(bars)
        _, day = ny_clock(bars["time"])
        end, found = t + pd.Timedelta(minutes=15), 0
        for d in day.unique():
            rows = np.flatnonzero(day == d)
            asia = [i for i in rows if t[i].hour >= 19 or t[i].hour < 3]
            window = [i for i in rows if 3 <= t[i].hour < 6]
            if len(asia) != 32 or not window:
                continue
            top, bottom = bars["high"][asia].max(), bars["low"][asia].min()
            first = next((i for i in window if bars["close"][i] > top or bars["close"][i] < bottom), None)
            got = [i for i in rows if sig["enter_long"][i] or sig["enter_short"][i]]
            self.assertEqual(got, [] if first is None else [first])
            if first is not None:
                found += 1
                self.assertEqual(bool(sig["enter_long"][first]), bars["close"][first] > top)
                self.assertAlmostEqual(sig["stop_distance"][first], top - bottom, places=12)
        self.assertGreater(found, 10)
        self.assertTrue(sig.loc[(end.dt.hour == 11) & (end.dt.minute == 30), "exit_long"].all())

    def test_turn_of_month_holds_the_last_day_and_the_first_three(self):
        bars, _, sig = setup("turn_of_month")
        _, day = ny_clock(bars["time"])
        for row in np.flatnonzero(sig["enter_long"]):
            d = day[row]
            self.assertNotEqual((d + pd.offsets.BDay(1)).month, d.month)
            leave = row + np.flatnonzero(sig["exit_long"][row:])[0]
            self.assertEqual(day[leave], d + pd.offsets.BDay(4))

    def test_gold_night_enters_after_rollover_and_leaves_at_london_open(self):
        bars, _, sig = setup("gold_night")
        fill = ny(bars).shift(-1)
        self.assertEqual(set(fill[sig["enter_long"]].dropna().dt.hour), {19})
        for row in np.flatnonzero(sig["enter_long"])[:-1]:
            leave = row + 1 + np.flatnonzero(sig["exit_long"][row + 1:])[0]
            self.assertEqual(fill[leave].hour, 3)


class Target(unittest.TestCase):
    @staticmethod
    def trades(r_by_month):
        rows = [(pd.Timestamp(2022, 1, 5, tz="UTC") + pd.DateOffset(months=m) + pd.Timedelta(days=i), r) for m, rs in enumerate(r_by_month) for i, r in enumerate(rs)]
        return pd.DataFrame({"entry_time": [t for t, _ in rows], "exit_time": [t for t, _ in rows], "net_r": [r for _, r in rows], "min_lot_risk_usd": 5.0})

    def test_empty_months_are_counted(self):
        months = month_paths(self.trades([[1.0], [], [-1.0, 2.0]]), pd.Timestamp("2022-04-20", tz="UTC"))
        self.assertEqual([m.tolist() for m in months], [[1.0], [], [-1.0, 2.0], []])

    def test_risk_needed_and_reachable(self):
        out = assess(self.trades([[1.0, 1.0]] * 12), pd.Timestamp("2022-12-20", tz="UTC"), TARGET, 1, 1.0)
        self.assertEqual((out["risk_usd_needed"], out["risk_pct_needed"], out["broken_within_12_months"], out["reachable"]), (50.0, 5.0, 0.0, True))
        self.assertEqual(out["usd_per_month_at_risk_limit"], 20.0)

    def test_a_losing_strategy_is_never_reachable(self):
        self.assertFalse(assess(self.trades([[-1.0], [0.5]]), pd.Timestamp("2022-02-20", tz="UTC"), TARGET, 1, 1.0)["reachable"])

    def test_broken_counts_the_low_inside_a_month(self):
        # เดือนจบบวก แต่ระหว่างเดือนขาดทุน 500 ก่อน
        self.assertEqual(broken_probability([np.array([-5.0, 6.0])], 100, TARGET, 1), 1.0)
        self.assertEqual(broken_probability([np.array([6.0, -5.0])], 100, TARGET, 1), 0.0)


if __name__ == "__main__":
    unittest.main()
