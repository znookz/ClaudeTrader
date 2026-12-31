import json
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
from signal_bot.engine import LONG, SHORT, Bar, Signal, check_exit, opposite_ok, signals
from signal_bot.exits import at_risk, check

RULE = tomllib.loads(CONFIG.read_text(encoding="utf-8"))  # ตาม config จริง
# เทสต์เดิม: เปิดกฎไม้สวนทาง และปิดกฎไม้ฝั่งเดียวกัน
CFG = {**RULE, "signal": {**RULE["signal"], "same_side_after_tp2": False, "opposite_between_tp": True}}
DAY0 = 1_790_000_000 // 86400 * 86400  # 00:00 UTC
T0 = DAY0 + 3600
ANY_SIDE = {**CFG, "signal": {**CFG["signal"], "opposite_between_tp": False}}  # ก่อนมีกฎไม้สวนทาง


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
        found = signals(walk(6000), {**CFG["signal"], "max_open": 1}, CFG["orders"])
        self.assertGreater(len(found), 20)
        self.assertEqual({s.side for s in found}, {LONG, SHORT})
        for a, b in zip(found, found[1:]):
            self.assertFalse(a.active)
            self.assertLessEqual(a.closed, b.signal_t)
        s = found[0]
        self.assertAlmostEqual(s.sl, s.entry - s.side * 10)
        self.assertEqual([round((t - s.entry) * s.side, 6) for t in s.targets], [5, 10, 20])

    def test_up_to_four_signals_of_any_side_are_open_with_the_lowest_free_number(self):
        found = signals(walk(6000), {**CFG["signal"], "max_open": 4}, CFG["orders"])
        most = same_side = 0
        for i, s in enumerate(found):
            still_open = [x for x in found[:i] if (x.closed or 10**12) > s.signal_t]
            self.assertLessEqual(len(still_open), 3)
            self.assertEqual(s.number, min({1, 2, 3, 4} - {x.number for x in still_open}))
            most = max(most, len(still_open) + 1)
            same_side += any(x.side == s.side for x in still_open)
        self.assertEqual(most, 4)
        self.assertGreater(same_side, 5)

    def test_a_signal_is_skipped_only_while_all_numbers_are_in_use(self):
        bars, free = walk(6000), {**ANY_SIDE["signal"], "max_open": 1000}
        every = {s.opened for s in signals(bars, free, CFG["orders"])}
        found = signals(bars, {**ANY_SIDE["signal"], "max_open": 4}, CFG["orders"])
        skipped = every - {s.opened for s in found}
        self.assertGreater(len(skipped), 0)
        for t in skipped:
            self.assertEqual(sum(s.opened < t and (s.closed or 10**12) > t - 60 for s in found), 4)

    def test_every_signal_is_the_rule_without_the_number_limit(self):
        bars = walk(6000)
        every = signals(bars, CFG["signal"], CFG["orders"], every=True)
        capped = {s.opened for s in signals(bars, CFG["signal"], CFG["orders"])}
        self.assertLess(capped, {s.opened for s in every})
        self.assertEqual([s.opened for s in every], [s.opened for s in signals(bars, {**ANY_SIDE["signal"], "max_open": 1000}, CFG["orders"])])

    def test_an_opposite_signal_needs_a_price_between_tp1_and_tp2_of_every_open_one(self):
        def ok(side, price, *held):
            return opposite_ok(CFG["signal"], CFG["orders"], side, price, list(held))

        buy, sell = (LONG, 100.0), (SHORT, 100.0)
        self.assertEqual([ok(SHORT, p, buy) for p in (95, 100, 104.9, 105, 110, 110.1)], [False, False, False, True, True, False])
        self.assertEqual([ok(LONG, p, sell) for p in (105, 100, 95.1, 95, 90, 89.9)], [False, False, False, True, True, False])
        self.assertTrue(ok(LONG, 100.1, buy) and ok(SHORT, 100.1, sell) and ok(SHORT, 100.1))
        self.assertEqual([ok(SHORT, p, buy, (LONG, 104.0)) for p in (108.9, 109, 110, 110.1)], [False, True, True, False])
        self.assertFalse(any(ok(SHORT, p / 10, buy, (LONG, 106.0)) for p in range(900, 1300)))  # ช่วงไม่ทับกัน
        self.assertTrue(opposite_ok(ANY_SIDE["signal"], CFG["orders"], SHORT, 100.0, [buy]))

    def test_the_chart_skips_exactly_the_signals_that_break_a_rule(self):
        bars, kept = walk(40000), {"opposite": 0, "same": 0}
        every = signals(bars, CFG["signal"], CFG["orders"], every=True)
        found = {s.opened: s for s in signals(bars, CFG["signal"], CFG["orders"])}
        for s in every:
            held = [x for x in found.values() if x.opened < s.opened and (x.closed or 10**12) > s.signal_t]
            runs = [x.side * (s.entry - x.entry) for x in held if x.side != s.side]
            fits = len(held) < 4 and all(5 <= r <= 10 for r in runs)
            self.assertEqual(s.opened in found, fits)
            if fits and held:
                kept["opposite" if runs else "same"] += 1
        self.assertGreater(min(kept.values()), 5)

    def test_bot_and_chart_take_the_same_signals(self):
        cfg = {**CFG, "replay": {**CFG["replay"], "slippage": 0.0}}
        blocked = 0
        for seed in range(25):
            bars = walk(1100, seed)  # จบก่อนเวลาหยุดเข้าและ flat
            chart = signals(bars, cfg["signal"], cfg["orders"], xcfg=CFG["exits"])
            done, why = replay(bars, signals(bars, cfg["signal"], cfg["orders"], every=True), cfg, 1e9, 100.0)
            self.assertEqual({s.opened: s.number for s in chart if not s.active}, {leg.open_t: leg.number for leg, *_ in done})
            blocked += why.get("opposite", 0)
        self.assertGreater(blocked, 20)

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


    def test_the_exit_rule_of_the_chart_ends_signals_like_the_replay_of_the_bot(self):
        cfg = {**CFG, "signal": {**CFG["signal"], "max_open": 1000}, "replay": {**CFG["replay"], "slippage": 0.0}}
        seen = {}
        for seed in range(25):
            bars = walk(1100, seed)  # จบก่อนเวลาหยุดเข้าและ flat
            chart = signals(bars, cfg["signal"], cfg["orders"], xcfg=CFG["exits"])
            done, _ = replay(bars, chart, cfg, 1e9, 100.0)
            bot = {leg.open_t: (t, reason, round(price, 6)) for leg, t, price, reason, _ in done}
            mine = {s.opened: (s.closed, s.end, round(s.out, 6)) for s in chart if not s.active}
            self.assertEqual(mine, bot)
            for _, end, _ in mine.values():
                seen[end] = seen.get(end, 0) + 1
        self.assertEqual(set(seen), {"tp", "sl", "back_tp1", "back_tp2"})

    def test_a_signal_that_opens_beyond_its_exit_ends_at_the_open(self):
        s = sig()
        check_exit(s, Bar(T0, 100, 111, 99, 110, 1, 0.2), 17.5)
        self.assertEqual((s.active, s.stage), (True, 1))
        check_exit(s, Bar(T0 + 60, 103, 104, 102, 103, 1, 0.2), 17.5)
        self.assertEqual((s.end, s.out), ("back_tp1", 103))


class SameSide(unittest.TestCase):
    """ไม้ฝั่งเดียวกันต้องรอให้ไม้ที่ถืออยู่ถึง TP2"""

    def test_the_chart_opens_a_same_side_signal_only_after_tp2(self):
        bars, later = walk(40000), 0
        every = signals(bars, RULE["signal"], RULE["orders"], every=True)
        found = {s.opened: s for s in signals(bars, RULE["signal"], RULE["orders"])}
        for s in every:
            held = [x for x in found.values() if x.opened < s.opened and (x.closed or 10**12) > s.signal_t]
            same = [x for x in held if x.side == s.side]
            zone = not RULE["signal"]["opposite_between_tp"] or all(
                5 <= x.side * (s.entry - x.entry) <= 10 for x in held if x.side != s.side)
            fits = (len(held) < 4 and zone
                    and all(len(x.hit_t) >= 2 and x.hit_t[1] <= s.signal_t for x in same))
            self.assertEqual(s.opened in found, fits)
            later += bool(fits and same)
        self.assertGreater(later, 5)

    def test_bot_and_chart_take_the_same_signals(self):
        cfg = {**RULE, "replay": {**RULE["replay"], "slippage": 0.0}}
        blocked = 0
        for seed in range(25):
            bars = walk(1100, seed)
            chart = signals(bars, cfg["signal"], cfg["orders"], xcfg=cfg["exits"])
            done, why = replay(bars, signals(bars, cfg["signal"], cfg["orders"], every=True), cfg, 1e9, 100.0)
            self.assertEqual({s.opened: s.number for s in chart if not s.active}, {leg.open_t: leg.number for leg, *_ in done})
            blocked += why.get("same_side", 0)
        self.assertGreater(blocked, 20)

    def test_the_live_bot_waits_for_tp2_of_the_held_order(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mt5, events = FakeMT5(), []
        bot = Live(RULE, mt5, True, clock=lambda: mt5.now, folder=Path(tmp.name))
        bot.log = lambda event, **data: events.append(data.get("why") or event)

        def enter(n, price):
            mt5.now, mt5.bid, mt5.ask = T0 + 600 * n + 2, price - 0.2, price
            bot.enter(sig(LONG, price, T0 + 600 * n))
            return events[-1]

        self.assertEqual([enter(1, 100.0), enter(2, 108.0)], ["order", "same_side"])
        mt5.bid, mt5.ask = 110.0, 110.2
        bot.manage()
        self.assertEqual(enter(3, 108.0), "order")
        self.assertEqual(enter(4, 109.0), "same_side")  # ไม้ที่สองยังไม่ถึง TP2

    def test_the_rule_needs_the_exit_rule(self):
        with self.assertRaises(SystemExit):
            check({**RULE, "exits": {**RULE["exits"], "enabled": False}})


class Gate(unittest.TestCase):
    def why(self, now=T0, bid=99.8, ask=100.0, held=(), start=10000.0, pnl=0.0, sides=()):
        return entry_block(CFG, now, sig(), bid, ask, held, sides, start, pnl, 100.0)

    def test_reasons(self):
        self.assertEqual(self.why(), "")
        self.assertEqual(self.why(now=DAY0 + (20 * 60 + 31) * 60), "session")
        self.assertEqual(self.why(bid=99.0), "spread")
        self.assertEqual(self.why(held=[10.0] * 3), "")
        self.assertEqual(self.why(held=[10.0] * 4), "max_open")
        self.assertEqual(self.why(held=[at_risk(LONG, 100.0, 0.0)]), "daily_loss_limit")  # ไม้ไม่มี SL
        self.assertEqual(self.why(bid=101.4, ask=101.6), "price_moved")
        self.assertEqual(self.why(sides=[(LONG, 99.0), (SHORT, 104.9)]), "opposite")
        self.assertEqual(self.why(sides=[(LONG, 99.0), (SHORT, 105.0)]), "")

    def test_daily_limit_counts_the_risk_of_open_orders_and_the_new_one(self):
        self.assertEqual(self.why(pnl=-189.0), "")  # 189 + 10 < 200
        self.assertEqual(self.why(pnl=-191.0), "daily_loss_limit")
        self.assertEqual(self.why(pnl=-161.0, held=[at_risk(SHORT, 100.0, 110.0)] * 3), "daily_loss_limit")  # 161 + 30 + 10
        self.assertEqual(self.why(start=400.0), "daily_loss_limit")  # 10 USD > 2% ของ 400
        # SL อยู่ที่ทุนหรือดีกว่า = ไม่มีความเสี่ยงเหลือ
        self.assertEqual(self.why(pnl=-185.0, held=[at_risk(LONG, 100.0, 105.0), at_risk(SHORT, 100.0, 100.0)]), "")


class Replay(unittest.TestCase):
    def run_bars(self, rows, s=None, start=T0, cfg=CFG, **more):
        bars = [Bar(start + 60 * i, *r, 1, 0.2) for i, r in enumerate(rows)] + [Bar(start + 60 * len(rows), 1, 1, 1, 1, 1, 0.2)]
        return replay(bars, [s or sig(t=start)], cfg, 10000.0, 100.0, **more)

    def test_one_order_per_signal_ends_at_tp3_or_the_stop(self):
        done, _ = self.run_bars([(99.8, 105.5, 99, 105), (105, 106, 89, 90)])  # ผ่าน TP1 แล้วกลับมาโดน SL
        self.assertEqual([(leg.leg, reason) for leg, _, _, reason, _ in done], [("TP3", "sl")])
        self.assertAlmostEqual(done[0][4], -10.2)  # เข้า 100.1 (slippage) ออก 89.9
        done, _ = self.run_bars([(99.8, 105.5, 99, 105), (105, 121, 104, 120)])
        self.assertEqual([(leg.leg, reason) for leg, _, _, reason, _ in done], [("TP3", "tp")])
        self.assertAlmostEqual(done[0][4], 19.9)

    def ends(self, rows, s=None, **more):
        done, _ = self.run_bars(rows, s, **more)
        return [(reason, round(pnl, 6)) for _, _, _, reason, pnl in done]

    def test_after_tp2_a_pullback_to_tp1_closes(self):
        up = (99.8, 110.5, 99, 110)
        self.assertEqual(self.ends([up, (110, 111, 104.9, 108)]), [("back_tp1", 4.8)])  # เข้า 100.1 ออก 104.9
        self.assertEqual(self.ends([up, (110, 111, 105.1, 108), (108, 121, 107, 120)]), [("tp", 19.9)])
        self.assertEqual(self.ends([up, (103, 104, 102, 103)]), [("back_tp1", 2.8)])  # เปิดข้ามจุดปิด = ได้ราคาเปิด
        self.assertEqual(self.ends([(99.8, 109.9, 99, 109), (109, 109, 89, 90)]), [("sl", -10.2)])  # ไม่ถึง TP2

    def test_near_tp3_a_pullback_to_tp2_closes(self):
        up = (99.8, 117.5, 99, 117)
        self.assertEqual(self.ends([up, (117, 118, 109.9, 112)]), [("back_tp2", 9.8)])
        self.assertEqual(self.ends([(99.8, 117.4, 99, 117), (117, 117.4, 109.9, 112), (112, 113, 104, 105)]), [("back_tp1", 4.8)])

    def test_short_side_of_the_exit_rule_uses_the_ask(self):
        s = sig(SHORT)
        self.assertEqual(self.ends([(100, 100.5, 89.7, 90), (90, 94.7, 89, 92), (92, 94.8, 91, 93)], s), [("back_tp1", 4.8)])

    def test_the_bar_that_reaches_a_target_is_read_by_its_close_or_as_the_worst_case(self):
        row = [(99.8, 110.5, 99, 109), (109, 121, 108, 120)]  # ต่ำสุด 99 อาจเกิดก่อนถึง TP2
        self.assertEqual(self.ends(row)[0][0], "tp")
        self.assertEqual(self.ends(row, worst_case=True)[0][0], "back_tp1")
        self.assertEqual(self.ends([(99.8, 110.5, 99, 104.5), (104.5, 121, 104, 120)])[0][0], "back_tp1")

    def test_rule_switched_off_holds_to_tp3_or_the_stop(self):
        off = {**CFG, "exits": {**CFG["exits"], "enabled": False}}
        rows = [(99.8, 118, 99, 117), (117, 117, 89, 90)]
        self.assertEqual(self.ends(rows, cfg=off), [("sl", -10.2)])

    def test_near_tp3_must_lie_between_tp2_and_tp3(self):
        for near in (10.0, 20.0, 5.0):
            with self.assertRaises(SystemExit):
                check({**CFG, "exits": {**CFG["exits"], "near_tp3": near}})

    def test_only_held_orders_use_a_number(self):
        bars = walk(6000)
        found = signals(bars, CFG["signal"], CFG["orders"], every=True)
        done, blocked = replay(bars, found, CFG, 1_000_000.0, 100.0)
        legs = sorted(((leg.open_t, end, leg.number) for leg, end, *_ in done))
        most = 0
        for t, _, number in legs:
            others = [n for a, b, n in legs if a < t <= b]  # ปิดในแท่งนี้ = ตอนเปิดแท่งยังถืออยู่
            self.assertLessEqual(len(others), 3)
            self.assertEqual(number, min({1, 2, 3, 4} - set(others)))
            most = max(most, len(others) + 1)
        self.assertEqual(most, 4)
        self.assertGreater(blocked["max_open"], 0)
        # หลังปิดหมดตอน flat ช่องว่างทันที แม้สัญญาณบนกราฟยังไม่จบ
        by_chart = {s.opened for s in signals(bars, CFG["signal"], CFG["orders"])}
        self.assertTrue({t for t, _, _ in legs} - by_chart)

    def test_flat_at_the_configured_time(self):
        start = DAY0 + (20 * 60 + 29) * 60
        done, _ = self.run_bars([(99.8, 100.5, 99.5, 100)] * 20, sig(t=start), start)
        self.assertEqual({(reason, (t - DAY0) // 60) for _, t, _, reason, _ in done}, {("flat", 20 * 60 + 45)})


class FakeMT5:
    """บัญชี hedging จำลอง: เลขไม้ = เลขออเดอร์, ทุกไม้เปิดในวินาทีเดียวกัน"""
    ACCOUNT_TRADE_MODE_DEMO, TRADE_RETCODE_DONE, TRADE_RETCODE_INVALID_FILL = 0, 10009, 10030
    ORDER_TYPE_BUY, ORDER_TYPE_SELL, POSITION_TYPE_BUY, TRADE_ACTION_DEAL, ORDER_TIME_GTC = 0, 1, 0, 1, 0
    TRADE_ACTION_SLTP = 6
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
        if r["action"] == self.TRADE_ACTION_SLTP:
            p = next(x for x in self.open if x.identifier == r["position"])
            p.sl, p.tp = r["sl"], r.get("tp", 0.0)  # ไม่ส่ง TP ไปด้วย = TP หาย
            return NS(retcode=10009, comment="", price=0.0, order=0)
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

    def bot(self, send=True, cfg=CFG):
        live = Live(cfg, self.mt5, send, clock=lambda: self.mt5.now, folder=self.dir)
        live.log = lambda event, **data: self.events.append((event, data))
        self.events = []
        return live

    def names(self):
        return [e for e, _ in self.events]

    def enter_many(self, bot, sides, first=1):
        for n, side in enumerate(sides, first):
            self.mt5.now = T0 + 600 * n + 2
            s = sig(side, 100.0 if side == LONG else 99.8, T0 + 600 * n)
            s.number = n
            bot.enter(s)

    def test_opens_one_order_with_the_third_target(self):
        bot = self.bot()
        bot.enter(sig())
        self.assertEqual([(r["volume"], r["sl"], r["tp"], r["comment"]) for r in self.mt5.sent], [(0.01, 90.0, 120.0, "CTS:1:TP3")])
        self.assertEqual([x.position_id for x in bot.legs], [501])

    def test_four_signals_are_held_side_by_side_and_a_fifth_waits(self):
        bot = self.bot(cfg=ANY_SIDE)
        self.enter_many(bot, [LONG, SHORT, LONG, LONG])
        bot.manage()
        self.assertEqual([p.type for p in self.mt5.open], [0, 1, 0, 0])
        self.assertEqual([r["comment"] for r in self.mt5.sent], [f"CTS:{n}:TP3" for n in (1, 2, 3, 4)])
        self.enter_many(bot, [SHORT], first=5)
        self.assertEqual((len(self.mt5.open), self.events[-1][1]["why"]), (4, "max_open"))

    def test_a_closed_order_frees_its_number_for_the_next_signal(self):
        bot = self.bot(cfg=ANY_SIDE)
        self.enter_many(bot, [LONG, SHORT, LONG, LONG])
        self.mt5.finish(502, 109.8, FakeMT5.DEAL_REASON_SL)
        bot.manage()
        self.enter_many(bot, [SHORT], first=5)  # สัญญาณมาพร้อมเลข 5 แต่ช่องที่ว่างคือ 2
        self.assertEqual(self.mt5.sent[-1]["comment"], "CTS:2:TP3")
        self.assertEqual(sorted(x.number for x in bot.legs), [1, 2, 3, 4])

    def enter_at(self, bot, n, side, price):
        """สัญญาณตัวที่ n ที่ราคา price → เหตุผลที่ข้าม หรือ order"""
        self.mt5.now = T0 + 600 * n + 2
        self.mt5.bid, self.mt5.ask = (price - 0.2, price) if side == LONG else (price, price + 0.2)
        bot.enter(sig(side, price, T0 + 600 * n))
        event, data = self.events[-1]
        return data.get("why", event)

    def test_a_signal_against_a_held_order_waits_for_tp1(self):
        bot = self.bot()
        got = [self.enter_at(bot, n, *x) for n, x in enumerate(
            [(LONG, 100.0), (SHORT, 99.0), (SHORT, 104.9), (LONG, 101.0), (SHORT, 105.5), (SHORT, 106.0), (LONG, 107.0)], 1)]
        self.assertEqual(got, ["order", "opposite", "opposite", "order", "opposite", "order", "opposite"])
        self.assertEqual([r["comment"] for r in self.mt5.sent], ["CTS:1:TP3", "CTS:2:TP3", "CTS:3:TP3"])

    def test_the_distance_is_measured_from_the_signal_price_also_after_the_stop_moved(self):
        bot = self.bot()
        self.mt5.ask = 100.9  # ได้ราคาแย่กว่าสัญญาณ 0.9
        bot.enter(sig())
        self.price(bot, 110.0)  # SL มาที่ทุน
        self.assertEqual(self.enter_at(bot, 1, SHORT, 105.2), "order")

    def test_an_order_missing_from_the_state_file_is_measured_from_its_fill(self):
        self.bot().enter(sig())
        (self.dir / "state.json").unlink()
        bot = self.bot()
        self.assertEqual([self.enter_at(bot, 1, SHORT, 104.0), self.enter_at(bot, 2, SHORT, 105.0)], ["opposite", "order"])

    def test_signals_the_bot_does_not_hold_take_no_number(self):
        bot = self.bot()
        self.enter_many(bot, [LONG], first=4)  # บนกราฟเป็นตัวที่ 4 แต่บอทยังไม่ถืออะไร
        self.assertEqual(self.mt5.sent[-1]["comment"], "CTS:1:TP3")

    def test_orders_left_by_the_three_order_version_are_still_managed(self):
        self.bot().enter(sig())
        path = self.dir / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["legs"][0].update(leg="TP1", tp=105.0)
        path.write_text(json.dumps(state), encoding="utf-8")
        self.mt5.finish(501, 105.0, FakeMT5.DEAL_REASON_TP)
        self.bot().manage()
        self.assertIn(",TP1,", (self.dir / "trades.csv").read_text(encoding="utf-8"))

    def test_same_signal_is_never_sent_twice_even_after_a_restart(self):
        self.bot().enter(sig())
        self.bot().enter(sig())
        self.assertEqual(len(self.mt5.sent), 1)

    def test_dry_run_sends_nothing(self):
        self.bot(send=False).enter(sig())
        self.assertEqual((self.mt5.sent, self.names()), ([], ["would_order"]))

    def test_a_rejected_order_is_not_recorded_and_the_next_signal_still_opens(self):
        self.mt5.fail = {1}
        bot = self.bot()  # ออเดอร์แรกไม่ผ่าน = ไม่มีไม้ถือ ตัวสวนทางจึงเข้าได้
        self.enter_many(bot, [LONG, SHORT])
        self.assertEqual([(x.number, x.position_id) for x in bot.legs], [(1, 502)])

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
        self.enter_many(bot, [LONG, LONG])
        self.mt5.finish(501, 120.0, FakeMT5.DEAL_REASON_TP)
        bot.manage()
        bot.manage()
        self.mt5.finish(502, 90.0, FakeMT5.DEAL_REASON_SL)
        bot.manage()
        rows = (self.dir / "trades.csv").read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual([(r.split(",")[2], r.split(",")[10]) for r in rows], [("1", "tp"), ("2", "sl")])

    def price(self, bot, bid):
        self.mt5.bid, self.mt5.ask = bid, bid + 0.2
        bot.manage()

    def levels(self):
        return [(p.sl, p.tp) for p in self.mt5.open]

    def last_reason(self):
        return (self.dir / "trades.csv").read_text(encoding="utf-8").splitlines()[-1].split(",")[10]

    def test_tp2_moves_the_stop_to_cost_and_a_pullback_to_tp1_closes(self):
        bot = self.bot()
        self.mt5.ask = 100.3  # ได้ราคาแย่กว่าสัญญาณ 0.3 · ทุน = ราคาที่ได้จริง
        bot.enter(sig())
        self.price(bot, 109.9)
        self.assertEqual(self.levels(), [(90.0, 120.0)])
        self.price(bot, 110.0)
        self.assertEqual(self.levels(), [(100.3, 120.0)])
        self.price(bot, 105.1)
        self.assertEqual((len(self.mt5.open), len(self.mt5.sent)), (1, 2))  # ไม่ส่งซ้ำ
        self.price(bot, 105.0)
        self.assertEqual(self.mt5.open, [])
        bot.manage()
        self.assertEqual((self.last_reason(), bot.legs), ("back_tp1", []))

    def test_near_tp3_moves_the_stop_to_tp1_and_a_pullback_to_tp2_closes(self):
        bot = self.bot()
        bot.enter(sig())
        for bid in (110.0, 117.4):
            self.price(bot, bid)
            self.assertEqual(self.levels(), [(100.0, 120.0)])
        self.price(bot, 117.5)
        self.assertEqual(self.levels(), [(105.0, 120.0)])
        self.price(bot, 110.1)
        self.assertEqual(len(self.mt5.open), 1)
        self.price(bot, 110.0)
        bot.manage()
        self.assertEqual((self.mt5.open, self.last_reason()), ([], "back_tp2"))

    def test_the_exit_rule_of_a_sell_uses_the_ask(self):
        bot = self.bot()
        s = sig(SHORT, 99.8)
        bot.enter(s)
        self.price(bot, 89.7)  # ask 89.9 ยังไม่ถึง TP2 = 89.8
        self.assertEqual(self.levels(), [(109.8, 79.8)])
        self.price(bot, 89.6)
        self.assertEqual(self.levels(), [(99.8, 79.8)])
        self.price(bot, 94.5)
        self.assertEqual(len(self.mt5.open), 1)
        self.price(bot, 94.6)
        self.assertEqual(self.mt5.open, [])

    def test_a_rejected_stop_move_is_tried_again_and_the_pullback_still_closes(self):
        self.mt5.fail = {2, 3}
        bot = self.bot()
        bot.enter(sig())
        self.price(bot, 110.0)
        self.assertEqual(self.levels(), [(90.0, 120.0)])
        self.price(bot, 108.0)  # ต่ำกว่า TP2 แล้ว แต่ขั้นไม่ถอย
        self.price(bot, 108.0)
        self.assertEqual(self.levels(), [(100.0, 120.0)])
        self.mt5.fail = {5}
        self.price(bot, 105.0)
        self.assertEqual(len(self.mt5.open), 1)
        self.price(bot, 105.0)
        self.assertEqual(self.mt5.open, [])

    def test_a_better_stop_set_by_hand_is_kept(self):
        bot = self.bot()
        bot.enter(sig())
        self.mt5.open[0].sl = 103.0
        self.price(bot, 110.0)
        self.assertEqual(self.levels(), [(103.0, 120.0)])

    def test_the_stage_survives_a_restart(self):
        bot = self.bot()
        bot.enter(sig())
        self.price(bot, 110.0)
        self.price(self.bot(), 105.0)
        self.assertEqual(self.mt5.open, [])

    def test_a_moved_stop_that_is_hit_is_recorded_as_such(self):
        bot = self.bot()
        bot.enter(sig())
        self.price(bot, 110.0)
        self.mt5.finish(501, 100.0, FakeMT5.DEAL_REASON_SL)
        bot.manage()
        self.assertEqual(self.last_reason(), "sl_moved")

    def test_orders_saved_before_the_exit_rule_existed_get_it_too(self):
        self.bot().enter(sig())
        path = self.dir / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        for key in ("stage", "why"):
            del state["legs"][0][key]
        path.write_text(json.dumps(state), encoding="utf-8")
        self.price(self.bot(), 110.0)
        self.assertEqual(self.levels(), [(100.0, 120.0)])

    def test_closes_everything_at_the_flat_time_and_only_its_own_trades(self):
        bot = self.bot()
        bot.enter(sig())
        self.mt5.open.append(NS(identifier=9, symbol="XAUUSDm", type=0, volume=0.01, price_open=100, sl=90, tp=0,
                                time=int(self.mt5.now), magic=0, profit=0.0, swap=0.0))
        bot.manage()
        self.assertEqual(len(self.mt5.open), 2)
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
