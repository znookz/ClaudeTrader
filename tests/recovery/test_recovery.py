import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from recovery_bot.core import LONG, SHORT, allowed, can_open, next_deficit, plan, signals
from recovery_bot.live import Live, PaperBroker
from recovery_bot.sim import Sim
from tools.data.config import REPO_ROOT
from tools.execution.broker import Quote

CFG = tomllib.loads((REPO_ROOT / "config" / "recovery_bot.toml").read_text(encoding="utf-8"))
RULES = CFG["rules"]
INFO = {"trade_contract_size": 100.0, "point": 0.001}


def random_bars(n=1500):
    close = 3000 + np.cumsum(np.random.default_rng(1).normal(0, 3, n))
    opened = np.r_[close[0], close[:-1]]
    return pd.DataFrame({"time": pd.date_range("2026-11-02", periods=n, freq="15min", tz="UTC"), "open": opened,
                         "high": np.maximum(opened, close) + 1, "low": np.minimum(opened, close) - 1, "close": close})


class CoreTest(unittest.TestCase):
    def test_signals_do_not_look_ahead(self):
        bars = random_bars()
        full = signals(bars, RULES)
        self.assertTrue((full["side"] != 0).any())
        for cut in (611, 903, 1201):
            pd.testing.assert_frame_equal(signals(bars.iloc[:cut], RULES), full.iloc[:cut])

    def test_plan_without_deficit_is_the_same_for_every_method(self):
        for method in ("none", "full", "split", "wider", "strict"):
            self.assertEqual(plan(RULES, method, 0, 2.0, 100), (0.01, 3.0, 4.5))

    def test_plan_in_deficit(self):
        self.assertEqual(plan(RULES, "none", 20, 2.0, 100), (0.01, 3.0, 4.5))
        self.assertEqual(plan(RULES, "full", 20, 2.0, 100)[0], 0.05)  # 22 / 4.5 ต่อ 1.00 lot
        self.assertEqual(plan(RULES, "split", 20, 2.0, 100)[0], 0.02)
        self.assertEqual(plan(RULES, "full", 100000, 2.0, 100)[0], RULES["max_lot"])
        self.assertEqual(plan(RULES, "wider", 8, 2.0, 100), (0.01, 3.0, 10.0))
        self.assertEqual(plan(RULES, "wider", 500, 2.0, 100), (0.01, 3.0, 12.0))  # ไม่เกิน 4R

    def test_gates(self):
        self.assertTrue(can_open(RULES, 0, 600, 0.2, 0.0, 0))
        self.assertFalse(can_open(RULES, 0, 600, 0.2, RULES["daily_goal_usd"], 0))
        self.assertFalse(can_open(RULES, 0, 600, 0.2, 0.0, RULES["max_trades_per_day"]))
        self.assertFalse(allowed("strict", 5, LONG, SHORT))
        self.assertTrue(allowed("strict", 0, LONG, SHORT))
        self.assertEqual(next_deficit(10, 4), 6)
        self.assertEqual(next_deficit(0, -3), 3)


class SimTest(unittest.TestCase):
    def bar(self, sim, at, o, h, l, side):
        sim.bar(pd.Timestamp(at, tz="UTC"), o, h, l, 0.0, side, 2.0, side)

    def test_stop_is_taken_first_then_recovered_later(self):
        sim = Sim(RULES, "full", INFO, 1000.0, 0.0)
        self.bar(sim, "2026-12-21 08:00", 100, 110, 90, LONG)  # ทั้ง SL และ TP อยู่ในแท่ง
        self.assertAlmostEqual(sim.deficit, 3.0)
        self.bar(sim, "2026-12-21 08:15", 100, 105, 99, LONG)
        self.assertEqual(sim.max_lot, 0.02)
        self.assertEqual(sim.deficit, 0.0)
        self.assertAlmostEqual(sim.balance, 1006.0)

    def test_short_loses_at_stop(self):
        sim = Sim(RULES, "none", INFO, 1000.0, 0.0)
        self.bar(sim, "2026-12-21 08:00", 100, 104, 99, SHORT)
        self.assertAlmostEqual(sim.trades[0], -3.0)

    def test_flat_time_closes(self):
        sim = Sim(RULES, "none", INFO, 1000.0, 0.0)
        self.bar(sim, "2026-12-21 18:45", 100, 101, 99, LONG)
        self.bar(sim, "2026-12-21 20:45", 101, 101, 101, 0)
        self.assertAlmostEqual(sim.trades[0], 1.0)

    def test_blown_account_is_refilled(self):
        sim = Sim(RULES, "none", INFO, 2.0, 0.0)
        self.bar(sim, "2026-12-21 08:00", 100, 100, 90, LONG)
        self.assertEqual((sim.blown, sim.deposits, sim.balance, sim.deficit), (1, 4.0, 2.0, 0.0))


class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0
    ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 2

    def __init__(self, trade_mode=0):
        self.trade_mode = trade_mode

    def account_info(self):
        return SimpleNamespace(server="demo", login=1, trade_mode=self.trade_mode, margin_mode=2)

    def symbol_info(self, symbol):
        return SimpleNamespace(trade_contract_size=100.0)


class LiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        bars = random_bars()
        side = signals(bars, RULES)["side"]
        # ตัดให้แท่งสุดท้ายเป็นสัญญาณ ในเวลาเทรดวันทำการ
        for i in range(1000, len(bars)):
            t = bars["time"].iloc[i]
            if side.iloc[i] and t.weekday() < 5 and 8 <= t.hour < 18:
                break
        self.bars, self.side = bars.iloc[: i + 1], int(side.iloc[i])
        self.now = self.bars["time"].iloc[-1].timestamp() + 901
        self.price = 3000.0
        self.broker = PaperBroker(lambda s: Quote(self.price, self.price, 0), 100.0)
        self.live = Live(json.loads(json.dumps(CFG)), FakeMT5(), False, Path(self.tmp.name), self.broker,
                         lambda: self.now)

    def step(self):
        self.live.step(lambda: self.bars)

    def test_refuses_a_real_account(self):
        with self.assertRaises(SystemExit):
            Live(CFG, FakeMT5(trade_mode=2), True, Path(self.tmp.name), self.broker)

    def test_order_has_stop_and_target_and_loss_is_remembered(self):
        self.step()
        self.assertEqual(len(self.broker.positions), 1)
        stop = self.broker.positions[0].stop_price
        self.assertGreater((3000.0 - stop) * self.side, 0)
        self.step()  # แท่งเดิม ไม่เปิดซ้ำ
        self.assertEqual(len(self.broker.positions), 1)
        self.price = stop
        self.step()
        self.assertGreater(self.live.state["deficit"], 0)
        self.assertEqual(self.broker.positions, [])

    def test_late_signal_and_stop_file_are_ignored(self):
        self.now += 60
        self.step()
        self.assertEqual(self.broker.positions, [])
        self.now -= 60
        self.live.state["bar"] = ""
        (Path(self.tmp.name) / "STOP").touch()
        self.step()
        self.assertEqual(self.broker.positions, [])


if __name__ == "__main__":
    unittest.main()
