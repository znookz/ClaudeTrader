import random
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from signal_bot.__main__ import CONFIG, Live
from signal_bot.book import entry_block, replay
from signal_bot.engine import LONG, SHORT, Bar, Signal, check_exit, signals

CFG = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
DAY0 = 1_790_000_000 // 86400 * 86400  # 00:00 UTC
T0 = DAY0 + 3600


def sig(side=LONG, entry=100.0, t=T0):
    return Signal(side, t - 60, t, entry, entry - side * 10, [entry + side * d for d in (5, 10, 20)], 0.2)


def walk(n, seed=1):
    rnd, price, out = random.Random(seed), 3600.0, []
    for i in range(n):
        o = price
        price += rnd.gauss(0, 1.5)
        out.append(Bar(T0 + 60 * i, o, max(o, price) + rnd.random(), min(o, price) - rnd.random(), price, rnd.randint(50, 200), 0.2))
    return out


class Engine(unittest.TestCase):
    def test_one_signal_at_a_time_with_the_levels_of_the_indicator(self):
        found = signals(walk(6000), {**CFG["signal"], "two_sides": False}, CFG["orders"])
        self.assertGreater(len(found), 20)
        self.assertEqual({s.side for s in found}, {LONG, SHORT})
        for a, b in zip(found, found[1:]):
            self.assertFalse(a.active)
            self.assertLessEqual(a.closed, b.signal_t)
        s = found[0]
        self.assertAlmostEqual(s.sl, s.entry - s.side * 10)
        self.assertEqual([round((t - s.entry) * s.side, 6) for t in s.targets], [5, 10, 20])

    def test_an_opposite_signal_opens_next_to_the_first_one(self):
        found = signals(walk(6000), {**CFG["signal"], "two_sides": True}, CFG["orders"])
        end = 10**12
        overlaps = 0
        for i, s in enumerate(found):
            still_open = [x for x in found[:i] if (x.closed or end) > s.signal_t]
            self.assertLessEqual(len(still_open), 1)
            for other in still_open:
                overlaps += 1
                self.assertEqual({other.side, s.side}, {LONG, SHORT})
                self.assertEqual({other.number, s.number}, {1, 2})
        self.assertGreater(overlaps, 5)

    def test_no_look_ahead(self):
        bars = walk(3000)
        full = signals(bars, CFG["signal"], CFG["orders"])
        for s in full[:15]:
            i = next(k for k, b in enumerate(bars) if b.t == s.opened)
            b = bars[i]  # ตอนเข้ายังรู้แค่ราคาเปิดของแท่งนี้
            cut = bars[:i] + [Bar(b.t, b.open, b.open, b.open, b.open, 1, 0.2)]
            got = signals(cut, CFG["signal"], CFG["orders"])[-1]
            self.assertEqual((got.opened, got.side, got.entry), (s.opened, s.side, s.entry))

    def test_a_different_history_start_ends_in_the_same_signals(self):
        bars = walk(12000, seed=3)
        a = signals(bars, CFG["signal"], CFG["orders"])[-10:]
        b = signals(bars[777:], CFG["signal"], CFG["orders"])[-10:]
        self.assertEqual([(s.opened, s.side) for s in a], [(s.opened, s.side) for s in b])

    def test_stop_wins_when_one_bar_touches_both(self):
        s = sig()
        check_exit(s, Bar(T0, 100, 125, 89, 100, 1, 0.2))
        self.assertEqual((s.active, s.hits), (False, 0))

    def test_short_exits_at_the_ask(self):
        s = sig(SHORT)
        check_exit(s, Bar(T0, 100, 100, 94.9, 95, 1, 0.2))  # ask ต่ำสุด 95.1 ยังไม่ถึง 95
        self.assertEqual(s.hits, 0)
        check_exit(s, Bar(T0, 100, 100, 94.8, 95, 1, 0.2))
        self.assertEqual(s.hits, 1)


class Gate(unittest.TestCase):
    def why(self, now=T0, bid=99.8, ask=100.0, held=(), start=10000.0, pnl=0.0):
        return entry_block(CFG, now, sig(), bid, ask, held, start, pnl, 100.0)

    def test_reasons(self):
        self.assertEqual(self.why(), "")
        self.assertEqual(self.why(now=DAY0 + (20 * 60 + 31) * 60), "session")
        self.assertEqual(self.why(bid=99.0), "spread")
        self.assertEqual(self.why(held=[(LONG, 100.0, 90.0)]), "previous_set_open")
        self.assertEqual(self.why(held=[(SHORT, 100.0, 110.0)] * 3), "")
        self.assertEqual(self.why(held=[(SHORT, 100.0, 0.0)]), "daily_loss_limit")  # ไม้ไม่มี SL
        self.assertEqual(self.why(bid=101.4, ask=101.6), "price_moved")

    def test_daily_limit_counts_the_risk_of_all_three_orders(self):
        self.assertEqual(self.why(pnl=-169.0), "")  # 169 + 30 < 200
        self.assertEqual(self.why(pnl=-171.0), "daily_loss_limit")
        self.assertEqual(self.why(pnl=-141.0, held=[(SHORT, 100.0, 110.0)] * 3), "daily_loss_limit")  # 141 + 30 + 30
        self.assertEqual(self.why(start=1000.0), "daily_loss_limit")  # 30 USD > 2% ของ 1,000


class Replay(unittest.TestCase):
    def run_bars(self, rows, s=None, start=T0):
        bars = [Bar(start + 60 * i, *r, 1, 0.2) for i, r in enumerate(rows)] + [Bar(start + 60 * len(rows), 1, 1, 1, 1, 1, 0.2)]
        return replay(bars, [s or sig(t=start)], CFG, 10000.0, 100.0)

    def test_targets_then_stop(self):
        done, _ = self.run_bars([(99.8, 105.5, 99, 105), (105, 106, 89, 90)])
        self.assertEqual([(leg.leg, reason) for leg, _, _, reason, _ in done], [("TP1", "tp"), ("TP2", "sl"), ("TP3", "sl")])
        self.assertAlmostEqual(done[0][4], 4.9)    # เข้า 100.1 (slippage) ออก 105
        self.assertAlmostEqual(done[1][4], -10.2)  # ออก 89.9

    def test_flat_at_the_configured_time(self):
        start = DAY0 + (20 * 60 + 29) * 60
        done, _ = self.run_bars([(99.8, 100.5, 99.5, 100)] * 20, sig(t=start), start)
        self.assertEqual({(reason, (t - DAY0) // 60) for _, t, _, reason, _ in done}, {("flat", 20 * 60 + 45)})


class FakeMT5:
    """บัญชี hedging จำลอง: เลขไม้ = เลขออเดอร์, ทุกไม้เปิดในวินาทีเดียวกัน"""
    ACCOUNT_TRADE_MODE_DEMO, TRADE_RETCODE_DONE, TRADE_RETCODE_INVALID_FILL = 0, 10009, 10030
    ORDER_TYPE_BUY, ORDER_TYPE_SELL, POSITION_TYPE_BUY, TRADE_ACTION_DEAL, ORDER_TIME_GTC = 0, 1, 0, 1, 0
    ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN = 1, 0, 2
    DEAL_ENTRY_IN, DEAL_ENTRY_OUT, DEAL_REASON_SL, DEAL_REASON_TP = 0, 1, 4, 5

    def __init__(self):
        self.now, self.mode, self.fail, self.broken = T0 + 2, 0, set(), False
        self.sent, self.open, self.deals = [], [], []
        self.bid, self.ask = 99.8, 100.0

    def account_info(self):
        return NS(trade_mode=self.mode, server="s", login=1, balance=10000.0)

    def symbol_info(self, _):
        return NS(point=0.001, digits=3, trade_contract_size=100.0)

    def symbol_info_tick(self, _):
        return NS(bid=self.bid, ask=self.ask)

    def last_error(self):
        return (-1, "x")

    def positions_get(self, symbol=None):
        return None if self.broken else tuple(self.open)

    def history_deals_get(self, *_, position=None):
        return tuple(d for d in self.deals if position in (None, d.position_id))

    def _deal(self, pid, entry, price, profit, reason=0):
        self.deals.append(NS(position_id=pid, entry=entry, price=price, profit=profit, commission=0.0, swap=0.0, fee=0.0,
                             reason=reason, time=int(self.now), symbol="XAUUSDm", magic=CFG["run"]["magic"]))

    def order_send(self, r):
        self.sent.append(r)
        if len(self.sent) in self.fail:
            return NS(retcode=10004, comment="requote", price=0.0, order=0)
        if "position" in r:
            self.finish(r["position"], r["price"], 0)
            return NS(retcode=10009, comment="", price=r["price"], order=999)
        ticket = 500 + len(self.sent)
        self.open.append(NS(identifier=ticket, symbol=r["symbol"], type=r["type"], volume=r["volume"], price_open=r["price"],
                            sl=r["sl"], tp=r["tp"], time=int(self.now), magic=r["magic"], profit=0.0, swap=0.0))
        self._deal(ticket, 0, r["price"], 0.0)
        return NS(retcode=10009, comment="", price=r["price"], order=ticket)

    def finish(self, ticket, price, reason):
        p = next(x for x in self.open if x.identifier == ticket)
        self.open.remove(p)
        self._deal(ticket, 1, price, (price - p.price_open) * (1 if p.type == 0 else -1), reason)


class LiveBot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.mt5 = Path(tmp.name), FakeMT5()

    def bot(self, send=True):
        live = Live(CFG, self.mt5, send, clock=lambda: self.mt5.now, folder=self.dir)
        live.log = lambda event, **data: self.events.append((event, data))
        self.events = []
        return live

    def names(self):
        return [e for e, _ in self.events]

    def test_opens_three_orders_with_one_stop_and_three_targets(self):
        bot = self.bot()
        bot.enter(sig())
        self.assertEqual([(r["volume"], r["sl"], r["tp"], r["comment"]) for r in self.mt5.sent],
                         [(0.01, 90.0, 105.0, "CTS:1:TP1"), (0.01, 90.0, 110.0, "CTS:1:TP2"), (0.01, 90.0, 120.0, "CTS:1:TP3")])
        self.assertEqual([x.position_id for x in bot.legs], [501, 502, 503])

    def test_second_signal_opens_without_touching_the_first(self):
        bot = self.bot()
        bot.enter(sig())
        self.mt5.now = T0 + 602
        second = sig(SHORT, 99.8, T0 + 600)
        second.number = 2
        bot.enter(second)
        bot.manage()
        self.assertEqual([p.type for p in self.mt5.open], [0, 0, 0, 1, 1, 1])
        self.assertEqual([r["comment"] for r in self.mt5.sent[3:]], ["CTS:2:TP1", "CTS:2:TP2", "CTS:2:TP3"])
        self.assertEqual([x.number for x in bot.legs], [1, 1, 1, 2, 2, 2])
        self.mt5.now = T0 + 1202
        bot.enter(sig(t=T0 + 1200))  # BUY ชุดแรกยังเปิดอยู่
        self.assertEqual((len(self.mt5.open), self.events[-1][1]["why"]), (6, "previous_set_open"))

    def test_same_signal_is_never_sent_twice_even_after_a_restart(self):
        self.bot().enter(sig())
        self.bot().enter(sig())
        self.assertEqual(len(self.mt5.sent), 3)

    def test_dry_run_sends_nothing(self):
        self.bot(send=False).enter(sig())
        self.assertEqual((self.mt5.sent, self.names()), ([], ["would_order"]))

    def test_one_rejected_order_keeps_the_other_two(self):
        self.mt5.fail = {2}
        bot = self.bot()
        bot.enter(sig())
        self.assertEqual([x.leg for x in bot.legs], ["TP1", "TP3"])

    def test_no_entry_when_late_stopped_or_positions_cannot_be_read(self):
        self.mt5.now = T0 + 30
        self.bot().enter(sig())
        self.assertEqual(self.events[0][1]["why"], "late")
        self.mt5.now = T0 + 62
        (self.dir / "STOP").touch()
        self.bot().enter(sig(t=T0 + 60))
        self.assertEqual(self.events[0][1]["why"], "stop_file")
        (self.dir / "STOP").unlink()
        self.mt5.now, self.mt5.broken = T0 + 122, True
        with self.assertRaises(RuntimeError):
            self.bot().enter(sig(t=T0 + 120))
        self.assertEqual(self.mt5.sent, [])

    def test_each_closed_leg_is_recorded_once(self):
        bot = self.bot()
        bot.enter(sig())
        self.mt5.finish(501, 105.0, FakeMT5.DEAL_REASON_TP)
        bot.manage()
        bot.manage()
        self.mt5.finish(502, 90.0, FakeMT5.DEAL_REASON_SL)
        self.mt5.finish(503, 90.0, FakeMT5.DEAL_REASON_SL)
        bot.manage()
        rows = (self.dir / "trades.csv").read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual([(r.split(",")[4], r.split(",")[10]) for r in rows], [("TP1", "tp"), ("TP2", "sl"), ("TP3", "sl")])

    def test_closes_everything_at_the_flat_time_and_only_its_own_trades(self):
        bot = self.bot()
        bot.enter(sig())
        self.mt5.open.append(NS(identifier=9, symbol="XAUUSDm", type=0, volume=0.01, price_open=100, sl=90, tp=0,
                                time=int(self.mt5.now), magic=0, profit=0.0, swap=0.0))
        bot.manage()
        self.assertEqual(len(self.mt5.open), 4)
        self.mt5.now = DAY0 + (20 * 60 + 45) * 60
        bot.manage()
        self.assertEqual([p.identifier for p in self.mt5.open], [9])

    def test_daily_limit_closes_and_blocks_the_day(self):
        bot = self.bot()
        bot.enter(sig())
        self.mt5.open[0].profit = -201.0
        bot.manage()
        self.assertEqual(self.mt5.open, [])
        self.mt5.now = T0 + 602
        bot.enter(sig(t=T0 + 600))
        self.assertEqual(self.events[-1], ("skip", {**self.events[-1][1], "why": "halted"}))

    def test_real_account_is_refused(self):
        self.mt5.mode = 2
        with self.assertRaises(SystemExit):
            self.bot()

    def test_orders_need_the_users_approval_in_the_config(self):
        if CFG["risk"]["approved_by_user"]:
            self.skipTest("ผู้ใช้อนุมัติแล้ว")
        got = subprocess.run([sys.executable, "-m", "signal_bot", "--send-orders"], cwd=CONFIG.parents[1], capture_output=True)
        self.assertNotEqual(got.returncode, 0)
        self.assertIn("approved_by_user", got.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
