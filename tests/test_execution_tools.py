import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from tools.analysis.config import load_analysis_config
from tools.execution import bot
from tools.execution.broker import DealSummary, OrderResult, Position, Quote
from tools.execution.config import Paths, load_execution_config
from tools.execution.journal import append_trade, log_event
from tools.execution.smoke import run_smoke
from tools.execution.safety import ExecutionBlocked, check_backtest_gate, check_mode
from tools.news.config import load_events_config
from tools.report.daily import load_trades, render_day
from tools.risk.config import load_risk_config
from tools.risk.manager import load_state
from tools.strategy.loader import load_params

EXEC = load_execution_config()
RISK = load_risk_config()
RISK["limits"]["risk_per_trade_pct"] = 0.5  # テストは設定ファイルの値に依存させない
PARAMS = load_params("donchian_trend")
NOW = datetime(2024, 3, 6, 15, 0, tzinfo=timezone.utc)
XAU_INFO = {
    "point": 0.01, "trade_tick_size": 0.01, "trade_tick_value": 1.0, "trade_contract_size": 100,
    "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01, "trade_stops_level": 0,
}


def make_bars(last_open: datetime, periods: int, freq: str, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 2000 + np.cumsum(rng.normal(0.1, 2.0, periods))
    return pd.DataFrame(
        {
            "time": pd.date_range(end=last_open, periods=periods, freq=freq, tz="UTC"),
            "open": close, "high": close + 2, "low": close - 2, "close": close, "spread": 10,
        }
    )


def stub_strategy(**flags):
    """最後の bar にだけ指定の signal を立てる偽 strategy。"""
    def generate_signals(d1, h4, params):
        n = len(h4)
        col = lambda name: np.array([False] * (n - 1) + [bool(flags.get(name, False))])
        enter = col("enter_long") | col("enter_short")
        return pd.DataFrame({
            "time": h4["time"], "enter_long": col("enter_long"), "enter_short": col("enter_short"),
            "exit_long": col("exit_long"), "exit_short": col("exit_short"),
            "stop_distance": np.where(enter, 20.0, np.nan),
            "entry_reason": np.where(enter, "テスト: H4 終値が高値を上抜け", ""),
        })
    return SimpleNamespace(generate_signals=generate_signals)


class FakeBroker:
    def __init__(self, now=NOW, equity=10_000.0, demo=True, spread_points=10):
        self.now, self.equity_value, self.demo, self.spread_points = now, equity, demo, spread_points
        self.positions, self.orders, self.closes, self.summary = [], [], [], None
        self.set_time(now)

    def set_time(self, now):
        last_open = now - timedelta(hours=4, minutes=10)
        self.d1 = make_bars(last_open.replace(hour=0, minute=0), 900, "D", 1)
        self.h4 = make_bars(last_open, 1800, "4h", 2)

    def is_demo(self): return self.demo
    def equity(self): return self.equity_value
    def get_bars(self, symbol, timeframe, hours, start_utc): return (self.d1 if timeframe == "D1" else self.h4).copy()
    def symbol_info(self, symbol): return dict(XAU_INFO)
    def quote(self, symbol): return Quote(bid=2034.9, ask=2035.0, spread_points=self.spread_points)
    def open_positions(self, symbol, magic): return list(self.positions)

    def market_order(self, symbol, side, lots, stop_price, comment, magic, deviation):
        self.orders.append({"side": side, "lots": lots, "stop_price": stop_price, "comment": comment})
        self.positions = [Position(7, symbol, side, lots, 2035.0, stop_price, pd.Timestamp(NOW))]
        return OrderResult(True, "done", position_id=7, fill_price=2035.0)

    def close_position(self, position, deviation):
        self.closes.append(position.id)
        return OrderResult(True, "done")

    def closed_deal_summary(self, position_id): return self.summary


class BotTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.paths = Paths(
            bot_state=d / "bot_state.json", trades_csv=d / "trades.csv", event_log=d / "log.jsonl",
            halt_file=d / "HALT", risk_state=d / "risk_state.json", events_json=d / "events.json", backtests_dir=d / "bt",
        )
        self.write_events([{"name": "CPI", "impact": "high", "time_utc": "2024-04-10T12:30:00+00:00"}])
        self.broker = FakeBroker()

    def write_events(self, events):
        self.paths.events_json.write_text(json.dumps(events))

    def ctx(self, module, send_orders=True, exec_cfg=None):
        return bot.Context(
            broker=self.broker, module=module, params=PARAMS, strategy="stub", symbol="XAUUSD",
            exec_cfg=exec_cfg or EXEC, risk_cfg=RISK, events_cfg=load_events_config(),
            analysis_cfg=load_analysis_config(), display_tz="UTC", paths=self.paths, send_orders=send_orders,
        )

    def names(self, events):
        return [e["event"] for e in events]


class EntryTest(BotTestCase):
    def test_approved_entry_sends_sized_order_with_stop(self):
        events = bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW)
        self.assertIn("order_sent", self.names(events))
        order = self.broker.orders[0]
        self.assertEqual(order["lots"], 0.02)
        self.assertAlmostEqual(order["stop_price"], 2035.0 - 20.0)
        trade = json.loads(self.paths.bot_state.read_text())["open_trade"]
        self.assertIn("上抜け", trade["entry_reason"])
        self.assertEqual(load_state(self.paths.risk_state, RISK).open_positions, 1)

    def test_dry_run_sends_nothing(self):
        events = bot.run_step(self.ctx(stub_strategy(enter_long=True), send_orders=False), NOW)
        self.assertIn("dry_run_would_order", self.names(events))
        self.assertEqual(self.broker.orders, [])

    def test_same_bar_is_not_processed_twice(self):
        ctx = self.ctx(stub_strategy(enter_long=True))
        bot.run_step(ctx, NOW)
        self.broker.positions = []
        bot.run_step(ctx, NOW + timedelta(minutes=1))
        self.assertEqual(len(self.broker.orders), 1)

    def test_risk_rejection_blocks_order(self):
        self.broker.spread_points = 500  # 中央値 10pt の 50 倍
        events = bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW)
        self.assertIn("risk_rejected", self.names(events))
        self.assertEqual(self.broker.orders, [])

    def test_event_blackout_blocks_order(self):
        self.write_events([{"name": "CPI", "impact": "high", "time_utc": (NOW + timedelta(hours=1)).isoformat()}])
        events = bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW)
        self.assertEqual(self.broker.orders, [])
        rejected = [e for e in events if e["event"] == "risk_rejected"][0]
        self.assertTrue(any("blackout" in r for r in rejected["rejections"]))

    def test_missing_event_calendar_fails_closed(self):
        self.paths.events_json.unlink()
        events = bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW)
        self.assertIn("blocked_no_event_calendar", self.names(events))
        self.assertEqual(self.broker.orders, [])

    def test_stale_signal_is_ignored(self):
        events = bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW + timedelta(hours=3))
        self.assertIn("signal_stale", self.names(events))
        self.assertEqual(self.broker.orders, [])

    def test_halt_file_blocks_entry(self):
        self.paths.halt_file.write_text("stop")
        events = bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW)
        self.assertIn("blocked_halt_file", self.names(events))
        self.assertEqual(self.broker.orders, [])

    def test_existing_position_blocks_new_entry(self):
        self.broker.positions = [Position(3, "XAUUSD", 1, 0.02, 2000.0, 1980.0, pd.Timestamp(NOW))]
        bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW)
        self.assertEqual(self.broker.orders, [])

    def test_contract_violation_stops_processing(self):
        bad = SimpleNamespace(generate_signals=lambda d1, h4, p: stub_strategy(enter_long=True).generate_signals(d1, h4, p).assign(entry_reason=""))
        events = bot.run_step(self.ctx(bad), NOW)
        self.assertIn("signal_contract_error", self.names(events))
        self.assertEqual(self.broker.orders, [])


class ExitAndJournalTest(BotTestCase):
    def open_position(self):
        bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW)

    def summary(self, reason, profit):
        return DealSummary(
            entry_time=pd.Timestamp(NOW), exit_time=pd.Timestamp(NOW + timedelta(hours=8)),
            entry_price=2035.0, exit_price=2015.0, profit=profit, swap=-1.0, commission=0.0, exit_reason=reason,
        )

    def test_exit_signal_closes_position_and_journal_says_signal(self):
        self.open_position()
        self.broker.set_time(NOW + timedelta(hours=4))
        events = bot.run_step(self.ctx(stub_strategy(exit_long=True)), NOW + timedelta(hours=4))
        self.assertEqual(self.broker.closes, [7])
        self.assertIn("close_sent", self.names(events))

        self.broker.positions, self.broker.summary = [], self.summary("manual", 30.0)
        bot.run_step(self.ctx(stub_strategy()), NOW + timedelta(hours=4, minutes=5))
        row = pd.read_csv(self.paths.trades_csv).iloc[0]
        self.assertEqual(row["exit_reason"], "signal")
        self.assertEqual(row["source"], "demo")

    def test_stop_out_is_journaled_and_updates_risk_state(self):
        self.open_position()
        self.broker.positions, self.broker.summary = [], self.summary("stop", -40.0)
        self.broker.equity_value = 9_959.0
        events = bot.run_step(self.ctx(stub_strategy()), NOW + timedelta(minutes=1))
        self.assertIn("trade_closed", self.names(events))

        row = pd.read_csv(self.paths.trades_csv).iloc[0]
        self.assertEqual(row["exit_reason"], "stop")
        self.assertAlmostEqual(row["pnl"], -41.0)
        self.assertLess(row["net_r"], -0.9)
        risk = load_state(self.paths.risk_state, RISK)
        self.assertEqual((risk.consecutive_losses, risk.open_positions), (1, 0))
        self.assertEqual(risk.equity, 9_959.0)

    def test_bot_trades_csv_feeds_the_daily_report(self):
        self.open_position()
        self.broker.positions, self.broker.summary = [], self.summary("stop", -40.0)
        bot.run_step(self.ctx(stub_strategy()), NOW + timedelta(minutes=1))
        trades = load_trades(self.paths.trades_csv, "UTC")
        text = render_day(trades, trades["entry_day"].iloc[0], risk_pct=0.5)
        self.assertIn("เหตุผลที่เข้า", text)
        self.assertIn("上抜け", text)
        self.assertIn("event_risk=clear", text)

    def test_history_missing_retries_later(self):
        self.open_position()
        self.broker.positions, self.broker.summary = [], None
        events = bot.run_step(self.ctx(stub_strategy()), NOW + timedelta(minutes=1))
        self.assertIn("closed_but_history_missing", self.names(events))
        self.assertIsNotNone(json.loads(self.paths.bot_state.read_text())["open_trade"])
        self.assertFalse(self.paths.trades_csv.exists())

    def test_day_boundary_resets_daily_reference_only(self):
        ctx = self.ctx(stub_strategy())
        bot.run_step(ctx, NOW)
        self.broker.equity_value = 9_900.0
        bot.run_step(ctx, NOW + timedelta(days=1))
        risk = load_state(self.paths.risk_state, RISK)
        self.assertEqual(risk.day_start_equity, 9_900.0)
        self.assertEqual(risk.week_start_equity, 10_000.0)

    def test_first_run_uses_real_equity_not_config_balance(self):
        self.broker.equity_value = 100_000.0
        bot.run_step(self.ctx(stub_strategy()), NOW)
        risk = load_state(self.paths.risk_state, RISK)
        self.assertEqual((risk.equity, risk.peak_equity), (100_000.0, 100_000.0))


class SafetyTest(unittest.TestCase):
    def cfg(self, mode="demo", live=False):
        c = copy.deepcopy(EXEC)
        c["mode"]["mode"], c["live"]["enabled"] = mode, live
        return c

    def test_demo_on_demo_account_ok(self):
        self.assertEqual(check_mode(self.cfg(), "demo", account_is_demo=True), "demo")

    def test_demo_config_on_real_account_blocked(self):
        with self.assertRaises(ExecutionBlocked):
            check_mode(self.cfg(), "demo", account_is_demo=False)

    def test_env_mismatch_blocked(self):
        with self.assertRaises(ExecutionBlocked):
            check_mode(self.cfg(), None, account_is_demo=True)
        with self.assertRaises(ExecutionBlocked):
            check_mode(self.cfg(), "live", account_is_demo=True)

    def test_live_disabled_by_default_is_blocked(self):
        with self.assertRaises(ExecutionBlocked):
            check_mode(self.cfg("live", live=False), "live", account_is_demo=False)

    def test_live_needs_config_env_and_real_account(self):
        self.assertEqual(check_mode(self.cfg("live", live=True), "live", account_is_demo=False), "live")
        with self.assertRaises(ExecutionBlocked):
            check_mode(self.cfg("live", live=True), "live", account_is_demo=True)

    def test_shipped_config_is_demo_and_live_off(self):
        self.assertEqual(EXEC["mode"]["mode"], "demo")
        self.assertFalse(EXEC["live"]["enabled"])

    def test_backtest_gate(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            with self.assertRaises(ExecutionBlocked):
                check_backtest_gate("s", "h1", base)
            (base / "s").mkdir()
            (base / "s" / "a.json").write_text(json.dumps(
                {"params_hash": "h1", "generated_at_utc": "2024-01-01", "verdict": {"status": "FAIL"}}))
            with self.assertRaises(ExecutionBlocked):
                check_backtest_gate("s", "h1", base)
            (base / "s" / "b.json").write_text(json.dumps(
                {"params_hash": "h1", "generated_at_utc": "2024-02-01", "verdict": {"status": "CRITERIA_MET"}}))
            check_backtest_gate("s", "h1", base)  # 最新が合格
            with self.assertRaises(ExecutionBlocked):
                check_backtest_gate("s", "other_hash", base)  # パラメータが違えば不可


class SmokeBroker(FakeBroker):
    def __init__(self, fail_close=False, **kw):
        super().__init__(**kw)
        self.fail_close = fail_close

    def close_position(self, position, deviation):
        self.closes.append(position.id)
        if self.fail_close:
            return OrderResult(False, "rejected")
        self.positions = []
        return OrderResult(True, "done")


class SmokeTest(BotTestCase):
    def run_smoke(self, broker=None):
        self.broker = broker or SmokeBroker()
        return run_smoke(self.ctx(stub_strategy(), send_orders=False), NOW, sleep=lambda s: None)

    def test_opens_and_closes_with_risk_sized_lots_and_touches_no_state(self):
        code = self.run_smoke()
        self.assertEqual(code, 0)
        self.assertEqual(len(self.broker.orders), 1)
        self.assertEqual(self.broker.closes, [7])
        self.assertEqual(self.broker.positions, [])
        self.assertFalse(self.paths.trades_csv.exists())
        self.assertFalse(self.paths.risk_state.exists())
        self.assertFalse(self.paths.bot_state.exists())

    def test_halt_file_blocks(self):
        self.paths.halt_file.write_text("")
        self.assertEqual(self.run_smoke(), 2)
        self.assertEqual(self.broker.orders, [])

    def test_missing_event_calendar_blocks(self):
        self.paths.events_json.unlink()
        self.assertEqual(self.run_smoke(), 2)
        self.assertEqual(self.broker.orders, [])

    def test_risk_rejection_blocks(self):
        self.assertEqual(self.run_smoke(SmokeBroker(equity=50.0)), 2)  # 最小ロットでもリスク超過
        self.assertEqual(self.broker.orders, [])

    def test_existing_smoke_position_blocks(self):
        broker = SmokeBroker()
        broker.positions = [Position(9, "XAUUSD", 1, 0.01, 2035.0, 2000.0, pd.Timestamp(NOW))]
        self.assertEqual(self.run_smoke(broker), 2)
        self.assertEqual(broker.orders, [])

    def test_failed_close_is_reported(self):
        self.assertEqual(self.run_smoke(SmokeBroker(fail_close=True)), 4)
        self.assertEqual(len(self.broker.closes), EXEC["smoke"]["close_attempts"])


class JournalTest(unittest.TestCase):
    def test_append_trade_writes_header_once(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.csv"
            append_trade(path, {"symbol": "XAUUSD", "net_r": 1.0})
            append_trade(path, {"symbol": "XAUUSD", "net_r": -1.0})
            self.assertEqual(len(pd.read_csv(path)), 2)
            self.assertEqual(path.read_text().count("entry_time"), 1)

    def test_log_event_is_json_lines(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "log.jsonl"
            log_event(path, "x", a=1)
            log_event(path, "y")
            lines = path.read_text().splitlines()
            self.assertEqual([json.loads(l)["event"] for l in lines], ["x", "y"])


class _FakeMT5:
    def __init__(self, account):
        self.account, self.calls = account, []

    def account_info(self):
        return self.account

    def shutdown(self):
        self.calls.append("shutdown")


class ReconnectTests(unittest.TestCase):
    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "log.jsonl"

    def test_skipped_when_connected(self):
        mt5 = _FakeMT5(account=object())
        self.assertFalse(bot.reconnect_if_lost(mt5, self.log))
        self.assertEqual(mt5.calls, [])

    def test_reconnects_when_account_info_is_none(self):
        mt5 = _FakeMT5(account=None)
        orig, bot.connect = bot.connect, lambda: "ok"
        try:
            self.assertTrue(bot.reconnect_if_lost(mt5, self.log))
        finally:
            bot.connect = orig
        self.assertEqual(mt5.calls, ["shutdown"])
        self.assertIn("mt5_reconnected", self.log.read_text(encoding="utf-8"))

    def test_failure_is_logged_not_raised(self):
        def boom():
            raise RuntimeError("down")
        orig, bot.connect = bot.connect, boom
        try:
            self.assertFalse(bot.reconnect_if_lost(_FakeMT5(account=None), self.log))
        finally:
            bot.connect = orig
        self.assertIn("mt5_reconnect_failed", self.log.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

