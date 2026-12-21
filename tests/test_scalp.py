import unittest

import numpy as np
import pandas as pd

from tools.backtest.baseline import build_random_signals
from tools.backtest.costs import Costs
from tools.backtest.engine import REASON_TIME, run_backtest
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy
from tools.strategy.scalp import (
    generate_squeeze_burst, generate_stretch_revert, generate_sweep_reversal, rsi, session_vwap,
)

BASE = 2000.0
BAR_HOURS = 5 / 60


def day(date: str, wide_until: str = "07:00", wide: float = 1.0, quiet: float = 0.3) -> pd.DataFrame:
    """UTC 1 日分の M5。wide_until より前は値幅 wide、以降は値幅 quiet の平らな bar（基準 BASE）。"""
    times = pd.date_range(f"{date} 00:00", periods=288, freq="5min", tz="UTC")
    rng = np.where(times < pd.Timestamp(f"{date} {wide_until}", tz="UTC"), wide, quiet)
    return pd.DataFrame({
        "time": times, "open": BASE, "high": BASE + rng / 2, "low": BASE - rng / 2, "close": BASE,
        "tick_volume": 100, "spread": 20,
    })


def put(df: pd.DataFrame, hhmm: str, open_, high, low, close) -> None:
    i = df.index[df["time"] == pd.Timestamp(f"{df['time'].iloc[0].date()} {hhmm}", tz="UTC")][0]
    df.loc[i, ["open", "high", "low", "close"]] = [open_, high, low, close]


def run(name: str, fn, df: pd.DataFrame, **override) -> pd.DataFrame:
    params = {**load_params(name), **override}
    return fn(df, df, params)


def entries(sig: pd.DataFrame) -> pd.DataFrame:
    return sig[sig["enter_long"] | sig["enter_short"]]


def stretch_day(date: str, drop_at: str = "08:00") -> pd.DataFrame:
    """07:00 以降は平ら、drop_at から 4 本続けて下落し、次の bar が小さな陽線。"""
    df = day(date)
    start = df.index[df["time"] == pd.Timestamp(f"{date} {drop_at}", tz="UTC")][0]
    px = BASE
    for k in range(4):
        df.loc[start + k, ["open", "high", "low", "close"]] = [px, px + 0.1, px - 1.1, px - 1.0]
        px -= 1.0
    df.loc[start + 4, ["open", "high", "low", "close"]] = [px, px + 0.4, px - 0.1, px + 0.3]
    return df


class TestIndicators(unittest.TestCase):
    def test_rsi_extremes(self):
        up = pd.Series(np.arange(30, dtype=float))
        down = pd.Series(np.arange(30, 0, -1, dtype=float))
        self.assertEqual(rsi(up, 5).iloc[-1], 100.0)
        self.assertLess(rsi(down, 5).iloc[-1], 1.0)
        self.assertTrue(rsi(up, 5).iloc[:5].isna().all())

    def test_vwap_resets_each_day_and_is_nan_before_start(self):
        df = pd.concat([day("2024-01-10"), day("2024-01-11")], ignore_index=True)
        v = session_vwap(df, 7 * 60)
        self.assertTrue(v[df["time"].dt.hour < 7].isna().all())
        self.assertAlmostEqual(v[df["time"] == pd.Timestamp("2024-01-11 09:00", tz="UTC")].iloc[0], BASE, places=6)


class TestStretchRevert(unittest.TestCase):
    NAME = "m5_stretch_revert"

    def test_long_after_stretch_down(self):
        sig = run(self.NAME, generate_stretch_revert, stretch_day("2024-01-10"))
        e = entries(sig)
        self.assertEqual(len(e), 1, e)
        row = e.iloc[0]
        self.assertTrue(row["enter_long"])
        self.assertEqual(row["time"], pd.Timestamp("2024-01-10 08:20", tz="UTC"))
        self.assertGreater(row["stop_distance"], 0)
        self.assertLessEqual(row["take_profit_distance"], 1.5 * row["stop_distance"] + 1e-9)
        self.assertEqual(row["max_hold_bars"], 6)
        self.assertEqual(validate_signals(sig, stretch_day("2024-01-10")), [])

    def test_flat_market_gives_nothing(self):
        self.assertEqual(len(entries(run(self.NAME, generate_stretch_revert, day("2024-01-10")))), 0)

    def test_no_entry_after_last_entry_time(self):
        late = stretch_day("2024-01-10", drop_at="19:30")
        self.assertEqual(len(entries(run(self.NAME, generate_stretch_revert, late))), 0)


class TestSqueezeBurst(unittest.TestCase):
    NAME = "m5_squeeze_burst"

    def burst_day(self, date="2024-01-10", close=2001.2):
        df = day(date, wide_until="07:00", quiet=0.2)
        put(df, "08:00", BASE, close + 0.1, BASE - 0.05, close)
        return df

    def test_long_burst_after_squeeze(self):
        df = self.burst_day()
        sig = run(self.NAME, generate_squeeze_burst, df)
        e = entries(sig)
        self.assertEqual(len(e), 1, e)
        row = e.iloc[0]
        self.assertTrue(row["enter_long"])
        self.assertEqual(row["time"], pd.Timestamp("2024-01-10 08:00", tz="UTC"))
        self.assertLess(row["stop_price"], BASE)
        self.assertAlmostEqual(row["take_profit_distance"], 1.2 * row["stop_distance"])
        self.assertEqual(validate_signals(sig, df), [])

    def test_oversized_burst_is_rejected_by_max_stop(self):
        """バーストの値幅が大きすぎて stop が max_stop_atr を超えるものは見送る。"""
        self.assertEqual(len(entries(run(self.NAME, generate_squeeze_burst, self.burst_day(close=2002.5)))), 0)

    def test_no_squeeze_no_signal(self):
        df = day("2024-01-10", wide_until="23:59", wide=1.0)  # ずっと荒い = 圧縮なし
        put(df, "08:00", BASE, 2001.3, BASE - 0.05, 2001.2)
        self.assertEqual(len(entries(run(self.NAME, generate_squeeze_burst, df))), 0)

    def test_weak_close_is_not_a_burst(self):
        df = day("2024-01-10", quiet=0.2)
        put(df, "08:00", BASE, 2002.4, BASE - 0.05, 2001.2)  # 上ヒゲが長く、終値が上位 25% にない
        self.assertEqual(len(entries(run(self.NAME, generate_squeeze_burst, df))), 0)


class TestSweepReversal(unittest.TestCase):
    NAME = "m5_sweep_reversal"

    def asian_day(self, date="2024-01-10"):
        """アジア時間は 1999-2001 を往復（値幅 2、bar の値幅 1）。"""
        df = day(date, wide_until="07:00", wide=1.0, quiet=0.3)
        asian = df["time"].dt.hour < 7
        up = (np.arange(len(df)) // 6) % 2 == 0
        df.loc[asian, "high"] = np.where(up, 2001.0, 2000.5)[asian.to_numpy()]
        df.loc[asian, "low"] = np.where(up, 2000.0, 1999.0)[asian.to_numpy()]
        return df

    def test_short_after_upside_sweep(self):
        df = self.asian_day()
        put(df, "07:20", 2000.8, 2001.5, 2000.7, 2001.3)  # 上抜け（まだ上で引ける）
        put(df, "07:25", 2001.3, 2001.4, 2000.4, 2000.5)  # 戻って引ける
        sig = run(self.NAME, generate_sweep_reversal, df)
        e = entries(sig)
        self.assertEqual(len(e), 1, e)
        row = e.iloc[0]
        self.assertTrue(row["enter_short"])
        self.assertEqual(row["time"], pd.Timestamp("2024-01-10 07:25", tz="UTC"))
        self.assertGreater(row["stop_price"], 2001.5)
        self.assertLessEqual(row["take_profit_distance"], 2000.5 - 1999.0 + 1e-9)  # 反対側（アジア安値）を越えない
        self.assertEqual(row["max_hold_bars"], 8)
        self.assertEqual(sig.attrs["funnel"]["accepted"], 1)
        self.assertEqual(validate_signals(sig, df), [])

    def test_sweep_never_reclaimed_gives_nothing(self):
        df = self.asian_day()
        for hhmm in ("07:20", "07:25", "07:30", "07:35"):
            put(df, hhmm, 2001.6, 2001.8, 2001.5, 2001.7)  # ずっと上
        self.assertEqual(len(entries(run(self.NAME, generate_sweep_reversal, df))), 0)

    def test_one_trade_per_day(self):
        df = self.asian_day()
        put(df, "07:20", 2000.8, 2001.5, 2000.7, 2001.3)
        put(df, "07:25", 2001.3, 2001.4, 2000.4, 2000.5)
        put(df, "08:00", 2000.5, 2001.6, 2000.4, 2001.4)
        put(df, "08:05", 2001.4, 2001.5, 2000.3, 2000.4)
        self.assertEqual(len(entries(run(self.NAME, generate_sweep_reversal, df))), 1)

    def test_missing_asian_bars_skip_the_day(self):
        df = self.asian_day()
        df = df[df["time"].dt.hour >= 3].reset_index(drop=True)  # アジア時間の 43% しかない
        put(df, "07:20", 2000.8, 2001.5, 2000.7, 2001.3)
        put(df, "07:25", 2001.3, 2001.4, 2000.4, 2000.5)
        self.assertEqual(len(entries(run(self.NAME, generate_sweep_reversal, df))), 0)


class TestNoLookahead(unittest.TestCase):
    """バーの途中で切って再計算しても過去の signal が変わらないこと。bar 数は日境界の倍数にしない。"""

    def check(self, name, frames):
        df = pd.concat(frames, ignore_index=True).iloc[:-37].reset_index(drop=True)
        module, params = load_strategy(name), load_params(name)
        full = module.generate_signals(df, df, params)
        self.assertGreaterEqual(len(entries(full)), 3, "検査が空振りにならないよう、signal が複数あること")
        problems = check_no_lookahead(module.generate_signals, df, df, params, BAR_HOURS, BAR_HOURS)
        self.assertEqual(problems, [])

    def test_stretch_revert(self):
        self.check("m5_stretch_revert", [stretch_day(f"2024-01-{d}") for d in (10, 11, 12, 15)])

    def test_squeeze_burst(self):
        self.check("m5_squeeze_burst", [TestSqueezeBurst().burst_day(f"2024-01-{d}") for d in (10, 11, 12, 15)])

    def test_sweep_reversal(self):
        frames = []
        for d in (10, 11, 12, 15):
            df = TestSweepReversal().asian_day(f"2024-01-{d}")
            put(df, "07:20", 2000.8, 2001.5, 2000.7, 2001.3)
            put(df, "07:25", 2001.3, 2001.4, 2000.4, 2000.5)
            frames.append(df)
        self.check("m5_sweep_reversal", frames)

    def test_a_cheating_strategy_is_caught(self):
        df = pd.concat([stretch_day(f"2024-01-{d}") for d in (10, 11, 12, 15)], ignore_index=True)
        df["close"] += np.random.default_rng(3).normal(0, 0.3, len(df))  # 次の bar が上か下かが毎回変わるように
        params = load_params("m5_stretch_revert")

        def cheat(d1, h4, p):
            out = generate_stretch_revert(d1, h4, p)
            out["enter_long"] = (h4["close"].shift(-1) > h4["close"]).to_numpy()  # 次の bar の終値を覗く
            return out

        self.assertTrue(check_no_lookahead(cheat, df, df, params, BAR_HOURS, BAR_HOURS))


class TestTimeStop(unittest.TestCase):
    COSTS = Costs(point=0.01, swap_long_points=0, swap_short_points=0, rollover3days=3, rollover_hour_utc=21,
                  slippage_spread_multiple=0.5, stop_slippage_spread_multiple=1.0, commission_points=0)

    def frame(self, n=30):
        t = pd.date_range("2024-01-10 08:00", periods=n, freq="5min", tz="UTC")
        return pd.DataFrame({"time": t, "open": BASE, "high": BASE + 0.1, "low": BASE - 0.1, "close": BASE, "spread": 10})

    def signals(self, h4, hold):
        n = len(h4)
        s = pd.DataFrame({
            "time": h4["time"], "enter_long": False, "enter_short": False, "exit_long": False, "exit_short": False,
            "stop_distance": np.nan, "entry_reason": "", "max_hold_bars": np.nan,
        })
        s.loc[5, ["enter_long", "stop_distance", "entry_reason"]] = [True, 5.0, "test"]
        s.loc[5, "max_hold_bars"] = hold
        return s

    def test_closes_after_max_hold_bars(self):
        h4 = self.frame()
        trades = run_backtest(h4, self.signals(h4, 3), self.COSTS, np.zeros(len(h4), bool))
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades["exit_reason"].iloc[0], REASON_TIME)
        self.assertEqual(trades["bars_held"].iloc[0], 3)

    def test_without_max_hold_position_stays_open_until_end(self):
        h4 = self.frame()
        sig = self.signals(h4, np.nan)
        trades = run_backtest(h4, sig, self.COSTS, np.zeros(len(h4), bool))
        self.assertEqual(trades["exit_reason"].iloc[0], "end_of_data")

    def test_random_baseline_inherits_the_hold_limit(self):
        h4 = self.frame(60)
        rng = np.random.default_rng(1)
        sig = build_random_signals(len(h4), h4["time"], np.arange(5, 40), 4, 0.5, np.array([5.0]), np.array([3]), 1.2, rng, 6.0)
        e = sig[sig["enter_long"] | sig["enter_short"]]
        self.assertTrue((e["max_hold_bars"] == 6.0).all())
        self.assertEqual(int(sig["max_hold_bars"].notna().sum()), 4)


if __name__ == "__main__":
    unittest.main()
