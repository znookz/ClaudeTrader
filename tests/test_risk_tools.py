import copy
import tempfile
import unittest
from pathlib import Path

from tools.risk.config import load_risk_config
from tools.risk.manager import (
    AccountState, TradeRequest, apply_closed_trade, evaluate, initial_state, load_state,
    register_open, save_state, start_new_day,
)

CFG = load_risk_config()
CFG["limits"]["risk_per_trade_pct"] = 0.5  # テストは設定ファイルの値に依存させない
LIM = CFG["limits"]
XAU = {
    "point": 0.01, "trade_tick_size": 0.01, "trade_tick_value": 1.0, "trade_contract_size": 100,
    "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
}


def state(equity=10_000.0, **kw):
    s = AccountState(equity=equity, peak_equity=equity, day_start_equity=equity, week_start_equity=equity)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def request(**kw):
    base = dict(symbol="XAUUSD", side=1, price=2035.0, stop_distance=20.0, spread_points=25, median_spread_points=25)
    base.update(kw)
    return TradeRequest(**base)


def cfg_with(section, **kw):
    c = copy.deepcopy(CFG)
    c[section].update(kw)
    return c


class SizingTest(unittest.TestCase):
    def test_lots_from_risk_and_stop(self):
        # 1 lot の stop 損失 = (20 + 0.25 spread) / 0.01 x $1 = $2025。許容リスク = 10000 x 0.5% = $50 → 0.0246 → 0.02 lot
        d = evaluate(request(), state(), XAU, CFG)
        self.assertTrue(d.approved)
        self.assertEqual(d.lots, 0.02)
        self.assertAlmostEqual(d.risk_money, 0.02 * 2025, places=2)
        self.assertLessEqual(d.risk_pct, LIM["risk_per_trade_pct"])

    def test_actual_risk_never_exceeds_target(self):
        for equity in (3_000, 7_777, 25_000, 120_000):
            d = evaluate(request(), state(equity), XAU, CFG)
            if d.approved:
                self.assertLessEqual(d.risk_money, equity * LIM["risk_per_trade_pct"] / 100 + 1e-6)

    def test_below_min_lot_is_rejected_not_rounded_up(self):
        d = evaluate(request(), state(1_000.0), XAU, CFG)
        self.assertFalse(d.approved)
        self.assertEqual(d.lots, 0.0)
        self.assertTrue(any("最小ロット" in r for r in d.rejections))

    def test_event_caution_halves_risk(self):
        normal = evaluate(request(), state(100_000.0), XAU, CFG)
        caution = evaluate(request(event_risk="caution"), state(100_000.0), XAU, CFG)
        self.assertTrue(caution.approved)
        self.assertLess(caution.lots, normal.lots * 0.6)
        self.assertTrue(caution.warnings)

    def test_high_volatility_reduces_risk(self):
        normal = evaluate(request(), state(100_000.0), XAU, CFG)
        high = evaluate(request(volatility_regime="high"), state(100_000.0), XAU, CFG)
        self.assertLess(high.lots, normal.lots)

    def test_volume_max_caps_lots(self):
        info = {**XAU, "volume_max": 0.01}
        c = cfg_with("limits", max_total_risk_pct=100)
        d = evaluate(request(), state(100_000.0), info, c)
        self.assertEqual(d.lots, 0.01)


class VetoTest(unittest.TestCase):
    def reasons(self, req=None, st=None, info=XAU, cfg=CFG):
        return evaluate(req or request(), st or state(), info, cfg).rejections

    def test_event_block(self):
        self.assertTrue(any("blackout" in r for r in self.reasons(request(event_risk="block"))))

    def test_daily_loss_limit(self):
        st = state(10_000.0, day_start_equity=10_000.0 / (1 - LIM["max_daily_loss_pct"] / 100) + 1)
        self.assertTrue(any("日次損失" in r for r in self.reasons(st=st)))

    def test_weekly_loss_limit(self):
        st = state(10_000.0, week_start_equity=10_000.0 / (1 - LIM["max_weekly_loss_pct"] / 100) + 1)
        self.assertTrue(any("週次損失" in r for r in self.reasons(st=st)))

    def test_drawdown_limit_stops_trading(self):
        st = state(10_000.0, peak_equity=10_000.0 / (1 - LIM["max_drawdown_pct"] / 100) + 1)
        self.assertTrue(any("ドローダウン" in r for r in self.reasons(st=st)))

    def test_consecutive_losses(self):
        st = state(consecutive_losses=LIM["max_consecutive_losses"])
        self.assertTrue(any("連敗" in r for r in self.reasons(st=st)))

    def test_halted_flag(self):
        self.assertTrue(any("手動停止" in r for r in self.reasons(st=state(halted=True))))

    def test_max_open_positions(self):
        st = state(open_positions=LIM["max_open_positions"])
        self.assertTrue(any("建玉数" in r for r in self.reasons(st=st)))

    def test_wide_spread_rejected(self):
        req = request(spread_points=25 * LIM["max_spread_median_multiple"] + 1)
        self.assertTrue(any("spread" in r for r in self.reasons(req)))

    def test_stop_too_tight_for_spread(self):
        req = request(stop_distance=0.5)  # spread 0.25 の 5 倍 (1.25) 未満
        self.assertTrue(any("コスト負け" in r for r in self.reasons(req)))

    def test_total_open_risk_limit(self):
        st = state(open_risk_money=10_000.0 * LIM["max_total_risk_pct"] / 100)
        cfg = cfg_with("limits", max_open_positions=5)
        self.assertTrue(any("建玉リスク合計" in r for r in self.reasons(st=st, cfg=cfg)))

    def test_notional_leverage_limit(self):
        cfg = cfg_with("sizing", max_notional_leverage=0.1)
        self.assertTrue(any("想定元本" in r for r in self.reasons(cfg=cfg)))

    def test_all_reasons_reported_together(self):
        st = state(halted=True, consecutive_losses=LIM["max_consecutive_losses"])
        d = evaluate(request(event_risk="block"), st, XAU, CFG)
        self.assertFalse(d.approved)
        self.assertGreaterEqual(len(d.rejections), 3)
        self.assertEqual((d.lots, d.risk_money), (0.0, 0.0))


class StateTest(unittest.TestCase):
    def test_losses_count_and_win_resets(self):
        s = initial_state(CFG)
        register_open(s, 50.0)
        apply_closed_trade(s, -50.0, 50.0)
        register_open(s, 50.0)
        apply_closed_trade(s, -50.0, 50.0)
        self.assertEqual(s.consecutive_losses, 2)
        register_open(s, 50.0)
        apply_closed_trade(s, 120.0, 50.0)
        self.assertEqual(s.consecutive_losses, 0)
        self.assertEqual((s.open_positions, s.open_risk_money), (0, 0.0))
        self.assertEqual(s.equity, CFG["account"]["starting_balance"] - 100.0 + 120.0)

    def test_peak_tracks_high_water_mark(self):
        s = initial_state(CFG)
        apply_closed_trade(s, 500.0, 0.0)
        apply_closed_trade(s, -200.0, 0.0)
        self.assertEqual(s.peak_equity, CFG["account"]["starting_balance"] + 500.0)
        self.assertEqual(s.equity, CFG["account"]["starting_balance"] + 300.0)

    def test_new_day_resets_reference(self):
        s = initial_state(CFG)
        apply_closed_trade(s, -100.0, 0.0)
        start_new_day(s)
        self.assertEqual(s.day_start_equity, s.equity)

    def test_save_and_load_roundtrip_and_default(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            self.assertEqual(load_state(path, CFG), initial_state(CFG))
            s = state(9_500.0, consecutive_losses=2)
            save_state(path, s)
            self.assertEqual(load_state(path, CFG), s)


class ConfigTest(unittest.TestCase):
    def test_shipped_limits_are_sane(self):
        shipped = load_risk_config()["limits"]  # 出荷時の設定そのものを検査する
        self.assertLess(shipped["max_daily_loss_pct"], shipped["max_drawdown_pct"])
        self.assertLessEqual(shipped["risk_per_trade_pct"], shipped["max_total_risk_pct"])
        self.assertLessEqual(shipped["risk_per_trade_pct"], shipped["max_daily_loss_pct"])


if __name__ == "__main__":
    unittest.main()
