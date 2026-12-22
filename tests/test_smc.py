import unittest

import numpy as np
import pandas as pd

from tests.test_orb import h1_for
from tools.analysis.indicators import atr
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy
from tools.strategy.smc import find_choch_events, generate_choch_ob_signals, generate_fvg_signals

CHOCH_PARAMS = {**load_params("smc_choch_ob"), "htf_bias": False, "swing_window": 2}
FVG_PARAMS = {**load_params("smc_fvg"), "htf_bias": False}
LONG, SHORT = 1, -1


def zigzag(waypoints, start="2024-01-10 08:00") -> pd.DataFrame:
    """(bar 番号, 価格) の折れ線を M15 にする。天井・底が同値にならないよう、後の bar ほど高値を高く/安値を低くする。"""
    idx, px = zip(*waypoints)
    close = np.interp(np.arange(idx[-1] + 1), idx, px)
    open_ = np.concatenate([[close[0]], close[:-1]])
    n = len(close)
    return pd.DataFrame({
        "time": pd.date_range(start, periods=n, freq="15min", tz="UTC"), "open": open_,
        "high": np.maximum(open_, close) + 0.3 + 0.01 * np.arange(n),
        "low": np.minimum(open_, close) - 0.3 - 0.01 * np.arange(n), "close": close, "spread": 10,
    })


def candles(rows, lead_in=20, start="2024-01-10 08:00") -> pd.DataFrame:
    """平らな導入部（ATR が小さく安定）の後に、(open, high, low, close) の行を並べる。"""
    flat = [(100.0, 100.3, 99.7, 100.0)] * lead_in
    data = np.array(flat + list(rows), dtype=float)
    return pd.DataFrame({
        "time": pd.date_range(start, periods=len(data), freq="15min", tz="UTC"),
        "open": data[:, 0], "high": data[:, 1], "low": data[:, 2], "close": data[:, 3], "spread": 10,
    })


BEARISH_THEN_BREAK = [(0, 110), (5, 120), (10, 100), (15, 115), (20, 95), (25, 118), (30, 118)]
BULLISH_THEN_BREAK = [(0, 110), (5, 100), (10, 120), (15, 105), (20, 125), (25, 100), (30, 100)]


class ChochTest(unittest.TestCase):
    def test_bullish_choch_after_lower_highs_and_lower_lows(self):
        m15 = zigzag(BEARISH_THEN_BREAK)
        events = find_choch_events(m15, 2)
        longs = [e for e in events if e[1] == LONG]
        self.assertEqual(len(longs), 1)
        t, _, origin = longs[0]
        self.assertGreater(t, 20)
        self.assertEqual(m15["low"].iloc[origin], m15["low"].iloc[origin - 2: origin + 3].min())  # 起点は局所の底
        self.assertGreater(m15["close"].iloc[t], 115)                                              # 直近の戻り高値を終値で上抜け

    def test_bearish_choch_after_higher_highs_and_higher_lows(self):
        events = find_choch_events(zigzag(BULLISH_THEN_BREAK), 2)
        self.assertEqual([e[1] for e in events], [SHORT])

    def test_no_choch_while_the_structure_simply_continues(self):
        up = [(0, 100), (5, 110), (10, 105), (15, 120), (20, 112), (25, 130), (30, 130)]  # 切り上がりが続くだけ
        self.assertEqual(find_choch_events(zigzag(up), 2), [])

    def test_a_swing_is_only_used_after_it_is_confirmed(self):
        m15 = zigzag(BEARISH_THEN_BREAK)
        full = find_choch_events(m15, 2)
        cut = find_choch_events(m15.iloc[:full[0][0] + 1], 2)
        self.assertEqual(cut, full)           # 発生 bar までのデータだけでも同じ判定
        self.assertEqual(find_choch_events(m15.iloc[:full[0][0]], 2), [])  # 1 本前までなら出ない

    def test_order_block_limit_order_geometry(self):
        m15 = zigzag(BEARISH_THEN_BREAK)
        sig = generate_choch_ob_signals(h1_for(m15), m15, CHOCH_PARAMS)
        self.assertEqual(validate_signals(sig, m15), [])
        row = sig[sig["enter_long"]].iloc[0]
        self.assertEqual(row["entry_type"], "limit")
        # stop は OB の安値から ATR バッファ分だけ下、limit は OB の中ほど（= stop より上、現在値より下）
        self.assertLess(row["stop_price"], row["entry_price"])
        self.assertLess(row["entry_price"], m15["close"].loc[row.name])
        self.assertAlmostEqual(row["stop_distance"], row["entry_price"] - row["stop_price"])
        self.assertAlmostEqual(row["take_profit_distance"], CHOCH_PARAMS["rr"] * row["stop_distance"])
        self.assertIn("CHoCH", row["entry_reason"])

    def test_htf_bias_blocks_signals_without_an_h1_trend(self):
        m15 = zigzag(BEARISH_THEN_BREAK)
        flat_h1 = h1_for(m15)  # 値動きのない H1 = トレンドなし
        blocked = generate_choch_ob_signals(flat_h1, m15, {**CHOCH_PARAMS, "htf_bias": True})
        self.assertFalse(blocked["enter_long"].any() or blocked["enter_short"].any())

    def test_signals_outside_the_session_are_ignored(self):
        m15 = zigzag(BEARISH_THEN_BREAK, start="2024-01-10 20:00")
        sig = generate_choch_ob_signals(h1_for(m15), m15, CHOCH_PARAMS)
        self.assertFalse(sig["enter_long"].any() or sig["enter_short"].any())

    def test_diagnostics_add_up(self):
        m15 = zigzag(BEARISH_THEN_BREAK)
        diag = {}
        sig = generate_choch_ob_signals(h1_for(m15), m15, CHOCH_PARAMS, diag)
        self.assertEqual(diag["accepted"], int(sig["enter_long"].sum() + sig["enter_short"].sum()))
        self.assertEqual(diag["choch_events"], diag["accepted"] + diag["blocked_by_session_or_bias"] + diag["no_order_block"] + diag["bad_geometry"])


class FvgTest(unittest.TestCase):
    BULL = [(100.0, 100.3, 99.7, 100.0),   # 1 本目
            (100.2, 103.2, 100.0, 103.0),  # impulse（陽線、実体 2.8）
            (103.0, 104.0, 101.0, 103.6)]  # 3 本目の安値 101.0 > 1 本目の高値 100.3 => ギャップ

    def test_bullish_gap_gives_limit_in_the_gap_with_stop_below_the_impulse(self):
        m15 = candles(self.BULL)
        sig = generate_fvg_signals(h1_for(m15), m15, FVG_PARAMS)
        self.assertEqual(validate_signals(sig, m15), [])
        row = sig[sig["enter_long"]].iloc[0]
        i = row.name
        a = float(atr(m15, 14).iloc[i - 1])
        self.assertAlmostEqual(row["entry_price"], 101.0 - 0.5 * (101.0 - 100.3))
        self.assertAlmostEqual(row["stop_price"], 100.0 - 0.1 * a)
        self.assertAlmostEqual(row["take_profit_distance"], 2.0 * (row["entry_price"] - row["stop_price"]))
        self.assertEqual(row["entry_type"], "limit")

    def test_bearish_gap_mirrors(self):
        rows = [(100.0, 100.3, 99.7, 100.0), (99.8, 100.0, 96.8, 97.0), (97.0, 99.0, 96.0, 96.4)]
        m15 = candles(rows)
        row = generate_fvg_signals(h1_for(m15), m15, FVG_PARAMS).pipe(lambda s: s[s["enter_short"]]).iloc[0]
        self.assertAlmostEqual(row["entry_price"], 99.0 + 0.5 * (99.7 - 99.0))  # ギャップ [99.0, 99.7] の下端から半分上
        self.assertGreater(row["stop_price"], row["entry_price"])

    def test_overlapping_candles_are_not_a_gap(self):
        rows = [self.BULL[0], self.BULL[1], (103.0, 104.0, 100.2, 103.6)]  # 3 本目の安値 100.2 < 1 本目の高値
        m15 = candles(rows)
        self.assertFalse(generate_fvg_signals(h1_for(m15), m15, FVG_PARAMS)["enter_long"].any())

    def test_weak_impulse_or_tiny_gap_is_ignored(self):
        weak = [self.BULL[0], (100.2, 100.8, 100.0, 100.7), (100.7, 101.2, 100.4, 101.0)]  # 実体 0.5 < ATR
        tiny = [self.BULL[0], self.BULL[1], (103.0, 104.0, 100.35, 103.6)]                 # ギャップ 0.05 < 0.3 ATR
        for rows in (weak, tiny):
            m15 = candles(rows)
            self.assertFalse(generate_fvg_signals(h1_for(m15), m15, FVG_PARAMS)["enter_long"].any())

    def test_htf_bias_and_session_gates(self):
        m15 = candles(self.BULL)
        self.assertFalse(generate_fvg_signals(h1_for(m15), m15, {**FVG_PARAMS, "htf_bias": True})["enter_long"].any())
        late = candles(self.BULL, start="2024-01-10 20:30")
        self.assertFalse(generate_fvg_signals(h1_for(late), late, FVG_PARAMS)["enter_long"].any())


class ContractAndLookaheadTest(unittest.TestCase):
    def frame(self, days=60, seed=8):
        rng = np.random.default_rng(seed)
        n = days * 96
        close = 2000 + np.cumsum(rng.normal(0, 1.2, n))
        open_ = np.concatenate([[close[0]], close[:-1]])
        return pd.DataFrame({
            "time": pd.date_range("2024-01-02", periods=n, freq="15min", tz="UTC"), "open": open_,
            "high": np.maximum(open_, close) + np.abs(rng.normal(0, 0.4, n)),
            "low": np.minimum(open_, close) - np.abs(rng.normal(0, 0.4, n)), "close": close, "spread": 20,
        })

    def test_both_strategies_satisfy_the_contract_and_have_no_lookahead(self):
        m15 = self.frame()
        for name, params in (("smc_choch_ob", CHOCH_PARAMS), ("smc_fvg", FVG_PARAMS)):
            module = load_strategy(name)
            sig = module.generate_signals(h1_for(m15), m15, params)
            self.assertEqual(validate_signals(sig, m15), [], name)
            self.assertTrue((sig["enter_long"] | sig["enter_short"]).sum() > 0, name)
            problems = check_no_lookahead(module.generate_signals, h1_for(m15), m15, params, 1.0, 0.25)
            self.assertEqual(problems, [], name)

    def test_shipped_params_load_with_intraday_profile_and_h1_m15(self):
        for name in ("smc_choch_ob", "smc_fvg"):
            params = load_params(name)
            self.assertEqual((params["timeframes"]["direction"], params["timeframes"]["signal"]), ("H1", "M15"))
            self.assertTrue(params["htf_bias"])
            self.assertIn("session_start_utc", params["intraday"])


class SignalProgramTest(unittest.TestCase):
    def params(self, **over):
        return {**load_params("smc_signal"), "htf_bias": False, **over}

    def gap_candles(self):
        """上昇 impulse + ギャップ（FVG 買い）。lead-in の後に 3 本。"""
        return candles([(100.0, 100.3, 99.7, 100.0), (100.0, 104.2, 99.9, 104.0), (104.2, 106.0, 103.0, 105.5)])

    def test_fvg_signal_passes_when_rsi_is_not_exhausted(self):
        m15 = self.gap_candles()
        out = generate_fvg_signals(h1_for(m15), m15, self.params())
        self.assertTrue(out["enter_long"].any())  # 前提: RSI ゲートなしでシグナルがある

    def test_rsi_gate_blocks_longs_when_overbought(self):
        from tools.strategy.smc import generate_signal_program
        m15 = self.gap_candles()
        free = generate_signal_program(h1_for(m15), m15, self.params(rsi_long_max=101, rsi_short_min=-1))
        blocked = generate_signal_program(h1_for(m15), m15, self.params(rsi_long_max=0, rsi_short_min=-1))
        self.assertTrue(free["enter_long"].any())
        self.assertFalse(blocked["enter_long"].any())

    def test_program_output_satisfies_contract_and_never_both_sides(self):
        from tools.strategy.smc import generate_signal_program
        m15 = self.gap_candles()
        out = generate_signal_program(h1_for(m15), m15, self.params(rsi_long_max=101, rsi_short_min=-1))
        self.assertEqual(validate_signals(out, m15), [])
        self.assertFalse((out["enter_long"] & out["enter_short"]).any())
        reason = out.loc[out["enter_long"], "entry_reason"].iloc[0]
        self.assertIn("RSI", reason)
        self.assertIn("FVG", reason)

    def test_shipped_strategy_has_no_lookahead(self):
        m15 = zigzag(BEARISH_THEN_BREAK + [(60, 100), (80, 130)])
        module, params = load_strategy("smc_signal"), {**load_params("smc_signal"), "htf_bias": False}
        self.assertEqual(check_no_lookahead(module.generate_signals, h1_for(m15), m15, params, 1, 0.25), [])


class SwingBreakTest(unittest.TestCase):
    PARAMS = {**load_params("swing_break"), "htf_trend": False, "swing_window": 2, "max_stop_atr": 100.0}

    def up_break(self):
        # 高値 112 を作り、押して 106（安値）、その後 112 を上抜ける
        return zigzag([(0, 100), (6, 112), (12, 106), (18, 120), (24, 121)])

    def test_long_break_of_swing_high_gives_market_entry_with_swing_low_stop(self):
        from tools.strategy.swing_break import generate_swing_break_signals
        m15 = self.up_break()
        diag = {}
        out = generate_swing_break_signals(h1_for(m15), m15, self.PARAMS, diag)
        self.assertEqual(validate_signals(out, m15), [])
        longs = np.flatnonzero(out["enter_long"].to_numpy())
        self.assertEqual(len(longs), 1)
        t = longs[0]
        self.assertGreater(m15["close"].iloc[t], 112)                      # 水平線を終値で上抜け
        self.assertLess(m15["close"].iloc[t - 1], 113)                     # 直前の足はまだ線の下（初回の終値ブレイク）
        self.assertLess(out["stop_price"].iloc[t], 106.0)                  # SL は押し安値の下
        self.assertAlmostEqual(out["take_profit_distance"].iloc[t], 2.0 * out["stop_distance"].iloc[t])
        self.assertIn("เบรก", out["entry_reason"].iloc[t])

    def test_each_line_fires_only_once(self):
        from tools.strategy.swing_break import generate_swing_break_signals
        out = generate_swing_break_signals(h1_for(self.up_break()), self.up_break(), self.PARAMS)
        self.assertEqual(int(out["enter_long"].sum()), 1)

    def test_mirror_short_break_of_swing_low(self):
        from tools.strategy.swing_break import generate_swing_break_signals
        m15 = zigzag([(0, 120), (6, 108), (12, 114), (18, 100), (24, 99)])
        out = generate_swing_break_signals(h1_for(m15), m15, self.PARAMS)
        self.assertEqual(validate_signals(out, m15), [])
        shorts = np.flatnonzero(out["enter_short"].to_numpy())
        self.assertEqual(len(shorts), 1)
        self.assertGreater(out["stop_price"].iloc[shorts[0]], 114.0)

    def test_stop_outside_atr_range_is_skipped(self):
        from tools.strategy.swing_break import generate_swing_break_signals
        diag = {}
        m15 = self.up_break()
        out = generate_swing_break_signals(h1_for(m15), m15, {**self.PARAMS, "max_stop_atr": 0.5}, diag)
        self.assertFalse(out["enter_long"].any())
        self.assertGreaterEqual(diag["stop_out_of_range"], 1)

    def test_session_gate_blocks_signals(self):
        from tools.strategy.swing_break import generate_swing_break_signals
        m15 = zigzag([(0, 100), (6, 112), (12, 106), (18, 120), (24, 121)], start="2024-01-10 17:00")
        out = generate_swing_break_signals(h1_for(m15), m15, self.PARAMS)
        self.assertFalse(out["enter_long"].any())

    def test_swing_trend_up_needs_higher_highs_and_higher_lows(self):
        from tools.strategy.swing_break import swing_trend
        h1 = zigzag([(0, 100), (6, 110), (12, 104), (18, 118), (24, 108), (30, 126), (36, 120)])
        up, down = swing_trend(h1, 2)
        self.assertTrue(up[-1] and not down[-1])
        down_h1 = zigzag([(0, 130), (6, 120), (12, 126), (18, 112), (24, 118), (30, 100), (36, 106)])
        up2, down2 = swing_trend(down_h1, 2)
        self.assertTrue(down2[-1] and not up2[-1])

    def test_swing_is_only_used_after_confirmation_and_no_lookahead(self):
        module = load_strategy("swing_break")
        m15 = zigzag([(0, 100), (6, 112), (12, 106), (18, 120), (24, 121), (30, 110), (36, 119), (42, 104)])
        params = {**load_params("swing_break"), "htf_trend": False, "swing_window": 2, "max_stop_atr": 100.0}
        self.assertEqual(check_no_lookahead(module.generate_signals, h1_for(m15), m15, params, 1, 0.25), [])


class SwingBreakSdTest(unittest.TestCase):
    PARAMS = {**load_params("swing_break_sd"), "htf_trend": False, "swing_window": 2, "max_stop_atr": 100.0}

    def path(self):
        """平らな base → 強い上昇 impulse（demand = 99.7〜100.3）→ 上昇して高値 106 → 押し → 106 を上抜ける。"""
        rows = [
            (100.0, 100.3, 99.7, 100.0), (100.0, 100.3, 99.7, 100.0),
            (100.0, 103.0, 99.9, 102.8),                                   # impulse
            (102.8, 104.0, 102.5, 103.8), (103.8, 104.5, 103.5, 104.4), (104.4, 106.0, 104.2, 105.8),
            (105.8, 105.9, 104.8, 105.0), (105.0, 105.2, 104.3, 104.5), (104.5, 104.7, 103.9, 104.0),
            (104.0, 104.6, 103.9, 104.4), (104.4, 106.5, 104.3, 106.4),    # 106 を終値で上抜け
            (106.4, 106.6, 106.0, 106.5),
        ]
        return candles(rows)

    def test_detect_demand_zone_from_base_before_bullish_impulse(self):
        from tools.strategy.swing_break_sd import DEMAND, SUPPLY, detect_zone
        m15 = self.path()
        o, h, l, c = (m15[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        zone = detect_zone(o, h, l, c, 0.6, 22, self.PARAMS)
        self.assertEqual(zone[0], DEMAND)
        self.assertAlmostEqual(zone[1], 99.7)
        self.assertAlmostEqual(zone[2], 100.3)
        self.assertIsNone(detect_zone(o, h, l, c, 0.6, 21, self.PARAMS))      # impulse ではない足
        self.assertEqual(detect_zone(o, h, -l + 300, c, 0.6, 22, self.PARAMS)[0], DEMAND)  # 種類は足の向きで決まる
        o2, c2 = o.copy(), c.copy()
        o2[22], c2[22] = c[22], o[22]                                            # 陰線の impulse は supply
        self.assertEqual(detect_zone(o2, h, l, c2, 0.6, 22, self.PARAMS)[0], SUPPLY)

    def test_nearest_zone_picks_closest_on_the_correct_side(self):
        from tools.strategy.swing_break_sd import DEMAND, SUPPLY, nearest_zone
        zones = [{"kind": DEMAND, "low": 90, "high": 92, "t": 0}, {"kind": DEMAND, "low": 95, "high": 97, "t": 1},
                 {"kind": DEMAND, "low": 104, "high": 106, "t": 2}, {"kind": SUPPLY, "low": 110, "high": 112, "t": 3},
                 {"kind": SUPPLY, "low": 120, "high": 122, "t": 4}, {"kind": SUPPLY, "low": 98, "high": 99, "t": 5}]
        self.assertEqual(nearest_zone(zones, DEMAND, 103)["low"], 95)     # 価格より完全に下の demand だけ
        self.assertEqual(nearest_zone(zones, SUPPLY, 103)["low"], 110)    # 価格より完全に上の supply だけ
        self.assertIsNone(nearest_zone(zones, DEMAND, 80))

    def test_break_uses_demand_zone_for_stop_and_capped_target(self):
        from tools.strategy.swing_break_sd import generate_swing_break_sd_signals
        m15 = self.path()
        diag = {}
        out = generate_swing_break_sd_signals(h1_for(m15), m15, self.PARAMS, diag)
        self.assertEqual(validate_signals(out, m15), [])
        longs = np.flatnonzero(out["enter_long"].to_numpy())
        self.assertEqual(len(longs), 1, diag)
        t = longs[0]
        # 最も近い demand は、ブレイク足自身が impulse となって作る直前の base（103.9 付近）。SL はその下（spec どおり）
        self.assertLess(out["stop_price"].iloc[t], 103.9)
        self.assertGreater(out["stop_price"].iloc[t], 99.7)
        self.assertAlmostEqual(out["take_profit_distance"].iloc[t], 3.0 * out["stop_distance"].iloc[t])  # supply なし = max_rr
        self.assertIn("demand", out["entry_reason"].iloc[t])

    def test_supply_zone_above_limits_the_target(self):
        from tools.strategy.swing_break_sd import generate_swing_break_sd_signals
        base = self.path()
        # 先頭に「平らな base → 強い陰線 impulse」を足して、価格の上（109.7〜110.3）に supply を作る
        top = candles([(110.0, 110.3, 109.7, 110.0)] * 3 + [(110.0, 110.1, 99.0, 99.2)])   # base は 3 本（base_max_bars）
        m15 = pd.concat([top, base], ignore_index=True)   # top は ATR が定まる導入部つき（ATR が NaN の足では zone を作らない）
        m15["time"] = pd.date_range("2024-01-10 00:00", periods=len(m15), freq="15min", tz="UTC")
        out = generate_swing_break_sd_signals(h1_for(m15), m15, {**self.PARAMS, "max_rr": 50.0})
        longs = np.flatnonzero(out["enter_long"].to_numpy())
        self.assertEqual(len(longs), 1)
        t = longs[0]
        close_t = m15["close"].iloc[t]
        self.assertLess(close_t + out["take_profit_distance"].iloc[t], 109.7)    # 目標は supply の手前
        self.assertIn("supply", out["entry_reason"].iloc[t])

    def test_no_zone_means_no_trade(self):
        from tools.strategy.swing_break_sd import generate_swing_break_sd_signals
        diag = {}
        m15 = zigzag([(0, 100), (6, 112), (12, 106), (18, 120), (24, 121)])
        out = generate_swing_break_sd_signals(h1_for(m15), m15, {**self.PARAMS, "impulse_body_atr": 1000.0}, diag)
        self.assertFalse(out["enter_long"].any())

    def test_no_lookahead(self):
        module = load_strategy("swing_break_sd")
        params = {**load_params("swing_break_sd"), "htf_trend": False, "swing_window": 2, "max_stop_atr": 100.0}
        m15 = self.path()
        self.assertEqual(check_no_lookahead(module.generate_signals, h1_for(m15), m15, params, 1, 0.25), [])


class AllDayVariantTest(unittest.TestCase):
    def test_only_session_start_differs_from_smc_fvg(self):
        base, variant = load_params("smc_fvg"), load_params("smc_fvg_allday")
        self.assertEqual(variant["intraday"]["session_start_utc"], "00:00")
        variant["intraday"]["session_start_utc"] = base["intraday"]["session_start_utc"]
        self.assertEqual(base, variant)


if __name__ == "__main__":
    unittest.main()
