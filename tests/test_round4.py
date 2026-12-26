import types
import unittest

import numpy as np
import pandas as pd

from backtests.winrate_lab.pairs import Leg, Pair
from backtests.winrate_lab.round4 import daily_t
from backtests.winrate_lab.target import halt_probability
from tests.test_winrate import HOURS, params, walk
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.fixing import is_gotobi
from tools.strategy.loader import load_strategy

M15 = pd.Timedelta(minutes=15)


def signals(name, symbol, weeks=60, **changes):
    bars, p = walk("M15", weeks, seed=2), {**params(name), "symbol": symbol, **changes}
    return bars, p, load_strategy(name).generate_signals(bars, bars, p)


def clock(times, tz):
    return set(times.dt.tz_convert(tz).dt.strftime("%H:%M"))


class Fixing(unittest.TestCase):
    def test_contract_and_no_lookahead(self):
        for name, symbol in (("fix_reversal", "EURUSDm"), ("fix_reversal", "GBPUSDm"), ("fix_reversal", "USDJPYm"), ("gotobi", "USDJPYm")):
            with self.subTest(f"{name} {symbol}"):
                bars, p, sig = signals(name, symbol, weeks=14)
                self.assertEqual(validate_signals(sig, bars), [])
                self.assertGreater(int((sig["enter_long"] | sig["enter_short"]).sum()), 3)
                self.assertEqual(check_no_lookahead(load_strategy(name).generate_signals, bars, bars, p, HOURS["M15"], HOURS["M15"], (0.5, 0.613, 0.777, 0.953)), [])

    def held(self, bars, sig, side):
        """(เวลาเข้า, เวลาออก) จากการไล่ทีละแท่ง: เข้าและออกที่ราคาเปิดแท่งถัดไป"""
        enter, leave = (sig["enter_long"], sig["exit_long"]) if side > 0 else (sig["enter_short"], sig["exit_short"])
        out = []
        for row in np.flatnonzero(enter)[:-1]:
            out.append((bars["time"][row + 1], bars["time"][row + 1 + np.flatnonzero(leave[row + 1:])[0] + 1]))
        return pd.DataFrame(out, columns=["entry", "exit"])

    def test_legs_follow_local_clocks_in_summer_and_winter(self):
        bars, _, sig = signals("fix_reversal", "EURUSDm")
        short, long = self.held(bars, sig, -1), self.held(bars, sig, 1)
        self.assertEqual((clock(short["entry"], "America/New_York"), clock(short["exit"], "America/New_York")), ({"02:00"}, {"08:15"}))
        tokyo = long[long["exit"].dt.tz_convert("America/New_York").dt.hour == 1]
        london = long.drop(tokyo.index)
        self.assertEqual((clock(tokyo["entry"], "Asia/Tokyo"), clock(tokyo["exit"], "America/New_York")), ({"10:00"}, {"01:45"}))
        self.assertEqual(clock(tokyo["entry"], "America/New_York"), {"20:00", "21:00"})
        self.assertEqual((clock(london["entry"], "America/New_York"), clock(london["exit"], "America/New_York")), ({"11:00"}, {"16:00"}))
        # ทุกวันทำการมีครบสามขา (ตัดช่วง warm-up ของ ATR)
        self.assertAlmostEqual(len(tokyo) / len(short), 1, delta=0.02)
        self.assertAlmostEqual(len(london) / len(short), 1, delta=0.02)

    def test_each_symbol_uses_only_its_own_legs(self):
        for symbol, buys, sells in (("GBPUSDm", {"11:00"}, {"02:00"}), ("USDJPYm", set(), {"20:00", "21:00"})):
            bars, _, sig = signals("fix_reversal", symbol)
            fill = bars["time"] + M15
            self.assertEqual((clock(fill[sig["enter_long"]], "America/New_York"), clock(fill[sig["enter_short"]], "America/New_York")), (buys, sells))

    def test_shift_moves_entries_and_exits(self):
        bars, _, sig = signals("fix_reversal", "GBPUSDm", start_shift_min=-30, end_shift_min=30)
        short = self.held(bars, sig, -1)
        self.assertEqual((clock(short["entry"], "America/New_York"), clock(short["exit"], "America/New_York")), ({"01:30"}, {"08:45"}))

    def test_random_window_ends_before_wide_spreads(self):
        bars, _, sig = signals("fix_reversal", "EURUSDm", weeks=14)
        minute = (bars["time"] + M15)[sig["eligible"]].dt.tz_convert("America/New_York")
        minute = minute.dt.hour * 60 + minute.dt.minute
        self.assertEqual((minute[minute >= 1000].min(), minute[minute < 1000].max()), (19 * 60, 10 * 60 + 30))

    def test_gotobi_dates(self):
        d = pd.Series(pd.date_range("2023-06-01", "2023-06-30"))
        # 10 มิ.ย. 2023 เป็นวันเสาร์ และ 25 เป็นวันอาทิตย์ จึงเลื่อนมาวันศุกร์ 9 และ 23
        self.assertEqual(d[is_gotobi(d, [5, 10, 15, 20, 25, 30])].dt.day.tolist(), [5, 9, 15, 20, 23, 30])

    def test_gotobi_buys_3_to_10_tokyo_tuesday_to_friday(self):
        bars, p, sig = signals("gotobi", "USDJPYm")
        t = self.held(bars, sig, 1)
        self.assertEqual((clock(t["entry"], "Asia/Tokyo"), clock(t["exit"], "Asia/Tokyo")), ({"03:00"}, {"10:00"}))
        date = t["entry"].dt.tz_convert("Asia/Tokyo").dt.tz_localize(None).dt.normalize()
        self.assertTrue(is_gotobi(date, p["gotobi_days"]).all())
        self.assertEqual(set(date.dt.day_of_week), {1, 2, 3, 4})


def make_pair(spread=(2.0, 3.0), swap=(-5.0, 1.0), seed=3, weeks=70, revert=0.02):
    a = walk("H1", weeks, seed=seed)
    rng, gap = np.random.default_rng(seed), np.zeros(len(a))
    for k in range(1, len(a)):
        gap[k] = gap[k - 1] * (1 - revert) + rng.normal(0, 0.002)
    close = a["close"].to_numpy() * 100
    first, second = close * np.exp(gap), close
    bars = lambda c, s: pd.DataFrame({"open": np.concatenate([[c[0]], c[:-1]]), "close": c, "spread": s})
    costs = types.SimpleNamespace(slippage_spread_multiple=0.5, swap_long_points=swap[0], swap_short_points=swap[1])
    info = {"point": 0.01, "bid": 100.0, "volume_min": 0.1, "trade_tick_value": 0.01, "trade_tick_size": 0.01}
    pair = Pair.__new__(Pair)
    pair.name, pair.time = "A/B", a["time"]
    ny = a["time"].dt.tz_convert("America/New_York")
    wide = ny.dt.hour.isin([17, 18]).to_numpy()
    pair.rule = {"lookback_days": 20, "entry_z": 2.0, "stop_sd": 2.0, "max_hold_days": 10}
    pair.a, pair.b = (Leg(n, bars(c, s), info, costs, 10, wide, 3) for n, c, s in (("A", first, spread[0]), ("B", second, spread[1])))
    pair.tradable, pair.blocked = ~wide, np.zeros(len(a), bool)
    pair.decide = np.flatnonzero((ny.dt.hour == 10).to_numpy())
    pair.nights = np.cumsum((ny.dt.hour == 17).to_numpy()).astype(float)
    return pair


class Pairs(unittest.TestCase):
    def test_profit_equals_a_plain_cash_account(self):
        pair = make_pair()
        trades = pair.trades()
        self.assertGreater(len(trades), 8)
        for t, r in zip(trades, pair.net_r(trades)):
            cash = 0.0
            for leg, side in ((pair.a, t["side"]), (pair.b, -t["side"])):
                units = 1000 / leg.open[t["i"]]
                buy, sell = (t["i"], t["j"]) if side > 0 else (t["j"], t["i"])
                cash += units * (leg.open[sell] - leg.spread[sell] / 2) - units * (leg.open[buy] + leg.spread[buy] * 1.5)
                cash += 1000 * (-5.0 if side > 0 else 1.0) * 0.01 / 100 * (pair.nights[t["j"]] - pair.nights[t["i"]])
            self.assertAlmostEqual(cash / 1000 / t["stop"], r, places=9)

    def test_second_implementation_agrees(self):
        pair = make_pair(seed=5)
        trades = pair.trades()
        i, j, side, stop = (np.array([t[k] for t in trades]) for k in ("i", "j", "side", "stop"))
        np.testing.assert_allclose(pair.fixed_exit(i, side, stop, j - i), pair.net_r(trades), atol=1e-10)

    def test_rules_from_a_plain_reading(self):
        pair = make_pair()
        ratio = np.log(pair.a.close / pair.b.close)
        seen = {t["reason"] for t in pair.trades()}
        self.assertTrue({"signal"} <= seen)
        for t in pair.trades():
            days = pair.decide[pair.decide < t["i"]][-20:]
            self.assertEqual(days[-1] + 1, t["i"])
            z = (ratio[days[-1]] - ratio[days].mean()) / ratio[days].std()
            self.assertGreaterEqual(abs(z), 2)
            self.assertEqual(t["side"], -1 if z > 0 else 1)
            self.assertAlmostEqual(t["stop"], 2 * ratio[days].std(), places=12)
            self.assertLessEqual(int(((pair.decide >= t["i"]) & (pair.decide < t["j"])).sum()), 10)

    def test_past_trades_do_not_change_when_later_data_is_removed(self):
        pair = make_pair()
        full, k = pair.trades(), 6000
        for leg in (pair.a, pair.b):
            leg.open, leg.close, leg.spread = leg.open[:k], leg.close[:k], leg.spread[:k]
        pair.time, pair.decide = pair.time[:k], pair.decide[pair.decide < k]
        part = [t for t in pair.trades() if t["reason"] != "end_of_data"]
        self.assertGreater(len(part), 3)
        self.assertEqual(part, full[:len(part)])

    def test_stop_exits_after_an_adverse_move(self):
        pair = make_pair(revert=0.0, seed=8)
        stops = [t for t in pair.trades() if t["reason"] == "stop"]
        self.assertGreater(len(stops), 2)
        for t in stops:
            path = -t["side"] * (pair.a.close[t["i"]:t["j"]] / pair.a.open[t["i"]] - pair.b.close[t["i"]:t["j"]] / pair.b.open[t["i"]])
            self.assertGreaterEqual(path[-1], t["stop"])
            self.assertTrue(pair.tradable[t["j"]])

    def test_only_costs_remain_when_nothing_moves(self):
        pair = make_pair()
        for leg in (pair.a, pair.b):
            leg.open, leg.close = np.full(len(leg.open), 100.0), np.full(len(leg.open), 100.0)
            leg.spread = np.full(len(leg.open), 0.02)
        pair.nights = np.zeros(len(pair.time))
        # สเปรด 2 bp: ขาละ สเปรด 1 ครั้ง + slippage ครึ่งสเปรด 2 ครั้ง = 4 bp รวมสองขา 8 bp
        self.assertAlmostEqual(float(pair.pnl(np.array([10]), np.array([50]), np.array([1]))[0]), -0.0008, places=12)


class Judging(unittest.TestCase):
    def test_daily_t_adds_up_trades_of_one_day_and_counts_empty_days(self):
        t = pd.DataFrame({"entry_time": pd.to_datetime(["2023-01-02 05:00"] * 2 + ["2023-01-04 05:00"], utc=True), "net_r": [1.0, 1.0, 1.0]})
        t["exit_time"] = t["entry_time"] + pd.Timedelta(hours=3)
        r = np.array([2.0, 0, 1, 0, 0])
        self.assertAlmostEqual(daily_t(t, pd.Timestamp("2023-01-06", tz="UTC"))[0], r.mean() / (r.std(ddof=1) / 5 ** 0.5), places=2)

    def test_halt_counts_drawdown_from_the_peak(self):
        cfg = {"capital_usd": 1000, "horizon_months": 12}
        self.assertEqual(halt_probability([np.array([20.0, -13.0])], 10, cfg, 10, 1, paths=20), 1.0)
        self.assertEqual(halt_probability([np.array([20.0, -9.0])], 10, cfg, 10, 1, paths=20), 0.0)


if __name__ == "__main__":
    unittest.main()
