import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from recovery_bot.core import LONG, SHORT, add_price, direction, load_rules, make_plan, next_deficit, stop_price
from recovery_bot.live import Live, PaperBroker
from recovery_bot.sim import Sim, h1_directions
from tools.data.config import REPO_ROOT
from tools.execution.broker import Quote

CFG = tomllib.loads((REPO_ROOT / "config" / "recovery_bot.toml").read_text(encoding="utf-8"))
INFO = {"trade_contract_size": 100.0, "point": 0.001, "swap_long": -473.9, "swap_short": 0.0, "swap_rollover3days": 3}
RULES = {"daily_goal_usd": 2.0, "ema_period": 3, "session_start_utc": "07:00", "session_end_utc": "20:00",
         "max_spread": 0.5, "lots": [0.01, 0.02], "step_usd": 5.0}


def sim_bars(rows, side=LONG, capital=1000.0, start="2026-12-21 08:00"):
    sim = Sim(RULES, INFO, capital, 0.0)
    for i, (o, h, l, c) in enumerate(rows):
        sim.bar(pd.Timestamp(start, tz="UTC") + pd.Timedelta(minutes=5 * i), o, h, l, c, 0.0, side)
    return sim


class CoreTest(unittest.TestCase):
    def test_levels_and_stop_for_both_sides(self):
        for side in (LONG, SHORT):
            plan = make_plan(RULES, side, 0)
            self.assertEqual(add_price(plan, 100, 1), 100 - 5 * side)
            self.assertIsNone(add_price(plan, 100, 2))
            self.assertEqual(stop_price(plan, 100), 100 - 10 * side)

    def test_carry_scales_only_while_in_deficit(self):
        rules = load_rules(CFG, "carry")
        clean, behind = make_plan(rules, LONG, 0), make_plan(rules, LONG, 500)
        self.assertEqual(clean.lots, rules["lots"])
        self.assertEqual(behind.lots[0], 0.02)
        self.assertEqual(behind.target_usd, 22.0)
        self.assertEqual(next_deficit(5, 22), 0)
        self.assertEqual(next_deficit(0, -40), 40)

    def test_direction(self):
        self.assertEqual(direction([1, 2, 3, 4], 3), LONG)
        self.assertEqual(direction([4, 3, 2, 1], 3), SHORT)
        self.assertEqual(direction([1, 2], 3), 0)

    def test_h1_direction_uses_closed_hours_only(self):
        times = pd.Series(pd.date_range("2026-12-21 00:00", periods=60, freq="5min", tz="UTC"))
        d = h1_directions(times, pd.Series(range(60), dtype=float), 2)
        self.assertEqual(d.index[0], pd.Timestamp("2026-12-21 01:00", tz="UTC"))


class SimTest(unittest.TestCase):
    def test_add_then_recover(self):
        sim = sim_bars([(100, 100.5, 99, 100), (99, 99, 94, 95), (95, 100, 95, 99)])
        day, reason, pnl, levels = sim.baskets[0]
        self.assertEqual((reason, levels), ("target", 2))
        self.assertAlmostEqual(pnl, 2.0)

    def test_stop_loses_the_basket(self):
        sim = sim_bars([(100, 100, 99, 99), (99, 99, 85, 86)])
        # 0.01 lot: -10 USD, 0.02 lot (เข้าที่ 95): -10 USD
        self.assertEqual(sim.baskets[0][1], "stop")
        self.assertAlmostEqual(sim.baskets[0][2], -20.0)

    def test_blown_account_is_refilled_and_counted(self):
        sim = sim_bars([(100, 100, 99, 99), (99, 99, 85, 86)], capital=15.0)
        self.assertEqual((sim.blown, sim.deposits, sim.balance), (1, 30.0, 15.0))

    def test_daily_goal_stops_new_baskets(self):
        sim = sim_bars([(100, 103, 100, 103), (103, 108, 103, 107)])
        self.assertEqual(len(sim.baskets), 1)

    def test_long_pays_swap_over_night(self):
        sim = sim_bars([(100, 100, 99, 99)], start="2026-12-21 19:55")
        sim.bar(pd.Timestamp("2026-12-22 00:00", tz="UTC"), 99, 99, 99, 99, 0.0, LONG)
        self.assertAlmostEqual(sim.fees, -0.4739)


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
        self.price = 100.0
        self.now = pd.Timestamp("2026-12-21 08:00", tz="UTC").timestamp()
        self.cfg = json.loads(json.dumps(CFG))
        self.cfg["rules"]["ema_period"] = 3
        self.broker = PaperBroker(lambda s: Quote(self.price, self.price, 0), 100.0)
        self.live = Live(self.cfg, FakeMT5(), False, Path(self.tmp.name), self.broker, lambda: self.now)

    def step(self, price):
        self.price, self.now = price, self.now + 2
        self.live.step(lambda: [1.0, 2.0, 3.0, 4.0])

    def test_refuses_a_real_account(self):
        with self.assertRaises(SystemExit):
            Live(self.cfg, FakeMT5(trade_mode=2), True, Path(self.tmp.name), self.broker)

    def test_open_add_close(self):
        self.step(100)
        self.step(95)  # ห่างไม่ถึง step 8
        self.assertEqual(len(self.broker.positions), 1)
        self.step(92)
        self.assertEqual(len(self.broker.positions), 2)
        self.step(97)  # ถัวแล้วกำไรถึงเป้า
        self.step(97)
        self.assertEqual(self.broker.positions, [])
        self.assertAlmostEqual(self.live.state["realized"], 2.0)
        self.step(97)  # ถึงเป้าวันแล้ว ไม่เปิดใหม่
        self.assertEqual(self.broker.positions, [])

    def test_broker_stop_is_recorded_as_loss(self):
        self.step(100)
        self.step(10)
        self.assertLess(self.live.state["deficit"], 0.01 + 90 * 1.0)
        self.assertLess(self.live.state["realized"], 0)

    def test_stop_file_blocks_new_basket(self):
        (Path(self.tmp.name) / "STOP").touch()
        self.step(100)
        self.assertEqual(self.broker.positions, [])


if __name__ == "__main__":
    unittest.main()
