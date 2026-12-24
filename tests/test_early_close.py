"""ทุกบอทต้องปิดไม้ก่อนตลาดปิดเร็ว และไม่เปิดไม้ใหม่"""
import tempfile
import tomllib
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

from handbook_bot.runner import Runner
from lab_bot.__main__ import CONFIG as LAB_CONFIG, Live
from tests.test_execution_tools import LIMIT_SIGNAL, NOW, BotTestCase, stub_strategy
from tools.execution import bot, early_close
from tools.execution.broker import Position


def ts(text):
    return datetime.fromisoformat(text + "+00:00").timestamp()


class TableCase(unittest.TestCase):
    """ใช้ตารางชั่วคราว: ปิด close_utc ของวันที่กำหนด (หยุดเปิด 60 นาที, ปิดไม้ 30 นาทีก่อน)"""

    def use(self, close: datetime):
        f = Path(tempfile.mkdtemp()) / "early_close.toml"
        f.write_text(f'stop_entries_minutes_before = 60\nflat_minutes_before = 30\n[close_utc]\n"{close:%Y-%m-%d}" = "{close:%H:%M}"\n', encoding="utf-8")
        p = patch.object(early_close, "CONFIG", f)
        p.start()
        self.addCleanup(p.stop)


class TableTest(unittest.TestCase):
    def test_real_config_on_christmas_eve(self):
        for when, stop, flat in (("2026-12-24T17:29", False, False), ("2026-12-24T17:30", True, False), ("2026-12-24T17:59", True, False),
                                 ("2026-12-24T18:00", True, True), ("2026-12-24T23:59", True, True), ("2026-12-23T18:30", False, False),
                                 ("2026-12-28T18:30", False, False)):
            self.assertEqual((early_close.entries_blocked(ts(when)), early_close.must_be_flat(ts(when))), (stop, flat), when)


class MainBotTest(TableCase, BotTestCase):
    def test_closes_position_before_early_close(self):
        self.broker.positions = [Position(9, "XAUUSD", 1, 0.02, 2000.0, 1980.0, pd.Timestamp(NOW))]
        self.use(NOW + timedelta(minutes=31))
        bot.run_step(self.ctx(stub_strategy()), NOW)
        self.assertEqual(self.broker.closes, [])
        self.use(NOW + timedelta(minutes=30))
        bot.run_step(self.ctx(stub_strategy()), NOW)
        self.assertEqual(self.broker.closes, [9])

    def test_no_new_entry_and_pending_cancelled(self):
        bot.run_step(self.ctx(stub_strategy(enter_long=True, extra=LIMIT_SIGNAL)), NOW)
        self.assertEqual(len(self.broker.pending), 1)
        self.use(NOW + timedelta(minutes=50))
        bot.run_step(self.ctx(stub_strategy()), NOW)
        self.assertEqual(len(self.broker.cancelled), 1)
        self.paths.bot_state.unlink()
        bot.run_step(self.ctx(stub_strategy(enter_long=True)), NOW)
        self.assertEqual(self.broker.orders, [])


class LabBotTest(TableCase):
    def live(self, now):
        b = Live.__new__(Live)
        b.cfg = tomllib.loads(LAB_CONFIG.read_text(encoding="utf-8"))
        b.symbol, b.magic, b.open, b.halted_day, b.dir = "X", 1, [], None, Path(tempfile.mkdtemp())
        b.broker, b.log = MagicMock(), MagicMock()
        b.broker.open_positions.return_value = [SimpleNamespace(id=7, open_time=now)]
        b._server_now = now.timestamp
        b.day_numbers = lambda: (1000.0, 0.0)
        return b

    def test_closes_only_when_close_is_near(self):
        now = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
        for minutes, closes in ((31, 0), (30, 1)):
            self.use(now + timedelta(minutes=minutes))
            b = self.live(now)
            b.manage()
            self.assertEqual(b.broker.close_position.call_count, closes)

    def test_no_entry(self):
        now = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
        self.use(now + timedelta(minutes=60))
        b = self.live(now)
        b.enter(SimpleNamespace(t=now.timestamp(), setup="s", level="l", side=1))
        b.broker.market_order.assert_not_called()
        self.assertEqual(b.log.call_args.kwargs["why"], "early_close")


class HandbookTest(TableCase):
    def test_saved_later_deadline_does_not_delay_the_close(self):
        now = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
        for minutes, closes in ((31, 0), (30, 1)):
            self.use(now + timedelta(minutes=minutes))
            r = Runner.__new__(Runner)
            plan = dict(setup=7, dir=1, entry=100, sl=90, tp=120, lot=0.01, risk_money=1.0, rr=2.0, spread=1, t=0, plan_id=1,
                        zone_kind="", key="k", tp_from_h1=False, from_m5=False)
            r.state = MagicMock(d={"position": {"plan": plan, "id": 5, "problem": "", "deadline": now.timestamp() + 9999}, "halt": None})
            r.c, r.orders, r.spec = MagicMock(), MagicMock(), SimpleNamespace(tick_size=1)
            r.c.positions.return_value = [SimpleNamespace(identifier=5, sl=90, tp=120, volume=0.01)]
            r.server_now = now.timestamp
            with patch("handbook_bot.runner.OrderPlan", lambda **k: SimpleNamespace(**k)):
                r.sync_position()
            self.assertEqual(r.orders.close.call_count, closes)

    def test_blocks_new_orders(self):
        now = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
        self.use(now + timedelta(minutes=60))
        r = Runner.__new__(Runner)
        r.folder, r.cfg, r.offset, r.gap, r.server_now = Path(tempfile.mkdtemp()), {"files": {"stop_file": "STOP"}}, 0, None, now.timestamp
        r.state, r.c, r.spec = MagicMock(d={"halt": None}), MagicMock(), MagicMock()
        r.c.trade_blockers.return_value, r.c.utc_offset.return_value = [], 0
        r.c.read_spec.return_value = r.spec
        self.assertEqual(len(r.system_blockers()), 1)
