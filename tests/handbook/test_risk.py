import unittest
from datetime import time

from handbook_bot.detectors import Bar
from handbook_bot.engine import FAIL_G4, FAIL_G8, OPENED, Signal
from handbook_bot.paper import PaperBook
from handbook_bot.risk import DAY, ContractSpec, Ledger, News, Policy, Quote, check_filters, decide, lot_size, price_order

from .helpers import T0, rules, tk

SPEC = ContractSpec(0.01, 1.0, 0.01, 100, 0.01, swap_long=-47.0)
NOON = T0 + 12 * 3600


def policy(close=time(20, 45), **kw):
    base = dict(rules=rules(), risk_pct=1.0, daily_limit_pct=2.0, max_orders_day=3, max_loss_streak=2, cool_s=1800,
                session_start=time(0), session_end=time(20, 45), spread_max=40, close_time=close)
    return Policy(**{**base, **kw})


def sig(d=1, ref=2332.80, tp=2349.0, obstacles=(), t=NOON):
    return Signal(1 if d > 0 else 2, d, t, d * tk(ref), d * tk(tp), [d * tk(x) for x in obstacles], "a", "z")


def q(p, spread=0.0):
    return Quote(tk(p), tk(p) + tk(spread))


class TestLot(unittest.TestCase):
    def test_handbook_table(self):
        for bal, pct, dist, want in ((1000, 1, 5, .02), (1000, .5, 5, .01), (1000, 2, 5, .04), (1000, 1, 3, .03), (1000, 1, 8, .01), (1000, 1, 10, .01),
                                     (1000, 1, 10.01, 0), (1000, .5, 15, 0), (1000, 1, 14, 0), (2000, 1, 4, .05), (500, 1, 12, 0)):
            self.assertEqual(lot_size(bal, pct, tk(dist), SPEC)[1], want, (bal, pct, dist))
        self.assertAlmostEqual(lot_size(1000, 1, tk(14), SPEC)[0], 0.0071, places=4)

    def test_volume_max(self):
        self.assertEqual(lot_size(1e9, 1, 100, SPEC)[1], 100)


class TestPricing(unittest.TestCase):
    def price(self, s, quote, bal=10000):
        return price_order(s, quote, policy(), SPEC, Ledger(bal, 0, bal))

    def test_buy_uses_ask(self):
        p, _ = self.price(sig(), q(2338.0, 0.2))
        self.assertEqual((p.entry, p.sl), (tk(2338.2), tk(2331.8)))

    def test_g3_nearest_unbroken_inside_only(self):
        p, codes = self.price(sig(obstacles=(2348.0, 2349.0, 2338.2, 2345.1)), q(2338.2))
        self.assertEqual((p.tp, p.tp_from_h1), (tk(2345.1), True))
        self.assertIn("G4:RR ต่ำกว่าเกณฑ์", codes)

    def test_g3_window_and_broken(self):
        from .helpers import Rig, bar
        r = Rig(h1_lookback=5)
        rows = [(10, 11, 9, 10), (10, 12, 9, 10), (10, 15, 9, 10), (10, 12, 9, 10), (10, 11, 9, 10)]
        for k, x in enumerate(rows):
            r.e.on_h1(bar(k, *x, sec=3600))
        v = r.e.views[1]
        self.assertEqual(v.signal(1, 0, 0, "a", "", 0).obstacles, [tk(15)])
        for k in range(5, 8):
            r.e.on_h1(bar(k, 10, 11, 9, 10, sec=3600))
        self.assertEqual(v.signal(1, 0, 0, "a", "", 0).obstacles, [tk(15)])  # ห่าง 5 แท่ง
        r.e.on_h1(bar(8, 10, 11, 9, 10, sec=3600))
        self.assertEqual(v.signal(1, 0, 0, "a", "", 0).obstacles, [])  # ห่าง 6 แท่ง
        v.h1.highs[-1].broken_idx = 1
        v.r = rules()
        self.assertEqual(v.signal(1, 0, 0, "a", "", 0).obstacles, [])

    def test_rr_boundary(self):
        # เสี่ยง 6.40 → ต้องได้อย่างน้อย 9.60
        self.assertEqual(self.price(sig(tp=2347.80), q(2338.2))[1], [])
        self.assertEqual(self.price(sig(tp=2347.79), q(2338.2))[1], ["G4:RR ต่ำกว่าเกณฑ์"])


class TestDayRules(unittest.TestCase):
    def codes(self, led, risk=10.0, t=NOON + 7200, news=None, pol=None, quote=None):
        return check_filters(t, quote or q(2300, .2), pol or policy(), led, news, risk)

    def day(self, *results):
        led = Ledger(1000)
        led.roll(NOON)
        for r in results:
            led.on_open(NOON)
            led.on_close(NOON, r)
        return led

    def test_day_a_and_b(self):
        self.assertEqual(self.codes(self.day(-10, 20)), [])
        self.assertEqual(self.codes(self.day(-10, 20, -10)), ["G8:ครบจำนวนออเดอร์ของวัน"])
        self.assertEqual(self.codes(self.day(-10, -10)), ["G8:แพ้ติดกันครบ", "G8:ขีดจำกัดขาดทุนต่อวัน"])

    def test_limit_function(self):
        self.assertTrue(self.day(-10).loss_limit_ok(0, 10, 2))
        self.assertFalse(self.day(-10).loss_limit_ok(0, 10.01, 2))
        self.assertFalse(self.day(-10).loss_limit_ok(1, 10, 2))
        self.assertEqual(self.day(30).day_loss, 0)

    def test_risk_money_constant_within_day(self):
        led = self.day(300)
        self.assertEqual((led.balance, led.day_start_balance), (1300, 1000))

    def test_carry_over_midnight(self):
        led = Ledger(1000)
        led.on_open(NOON)
        self.assertEqual(led.opened, 1)
        led.on_close(NOON + DAY, -10)
        self.assertEqual((led.opened, led.streak, led.day_loss, led.day_start_balance), (0, 1, 10, 1000))

    def test_zero_is_not_a_loss(self):
        self.assertEqual(self.day(-10, 0).streak, 0)

    def test_cooldown(self):
        led = self.day(-10)
        self.assertEqual(self.codes(led, t=NOON + 1799), ["G8:ยังไม่พ้นเวลาพัก"])
        self.assertEqual(self.codes(led, t=NOON + 1800), [])

    def test_news(self):
        ev = [(NOON - 30 * DAY, "CPI"), (NOON, "CPI"), (NOON + 30 * DAY, "CPI")]
        led = Ledger(1000, NOON // DAY, 1000)
        n = News(ev, 30, ("CPI",))
        for dt, blocked in ((-1801, False), (-1800, True), (1800, True), (1801, False)):
            self.assertEqual(bool(self.codes(led, t=NOON + dt, news=n)), blocked)
        self.assertTrue(News(ev, 30, ("CPI", "NFP")).missing(NOON))
        self.assertEqual(n.missing(NOON + 31 * DAY), ["CPI"])  # ปฏิทินหมดอายุ = ไม่เปิดออเดอร์

    def test_spread_and_session(self):
        led = Ledger(1000, NOON // DAY, 1000)
        self.assertEqual(self.codes(led, quote=q(2300, .40)), [])
        self.assertEqual(self.codes(led, quote=q(2300, .41)), ["G8:Spread กว้าง"])
        self.assertEqual(self.codes(led, t=T0 + 20 * 3600 + 2700), ["G8:นอกช่วงเวลา"])
        self.assertEqual(self.codes(led, t=T0 + 20 * 3600 + 1800), [])
        self.assertTrue(policy(None, session_start=time(22), session_end=time(3)).in_session(T0 + 3600))

    def test_decide_status(self):
        led = Ledger(10000, NOON // DAY, 10000)
        self.assertEqual(decide(sig(), q(2338.2), policy(), SPEC, led, None).outcome.status, OPENED)
        self.assertEqual(decide(sig(tp=2340), q(2338.2), policy(), SPEC, led, None).outcome.status, FAIL_G4)
        self.assertEqual(decide(sig(tp=2340), q(2338.2, .5), policy(), SPEC, led, None).outcome.status, FAIL_G8)


class TestPaper(unittest.TestCase):
    def book(self, d=1, slip=0, close=time(20, 45), **s):
        pol = policy(close)
        plan, _ = price_order(sig(d, **s), q(2338.2, .2 if d < 0 else 0), pol, SPEC, Ledger(10000, 0, 10000))
        b = PaperBook(SPEC, pol, slip, 0.0, 21)
        b.open(plan, NOON)
        return b, plan

    def bar(self, o, h, l, c, t=NOON, spread=0):
        return Bar(t, tk(o), tk(h), tk(l), tk(c), spread)

    def test_sl_and_tp_same_bar_counts_as_sl(self):
        b, p = self.book()
        t = b.on_bar(self.bar(2338, 2350, 2331, 2340), 900)
        self.assertEqual((t.reason, round(t.r, 6)), ("SL", -1.0))

    def test_gaps(self):
        b, p = self.book()
        t = b.on_bar(self.bar(2330, 2331, 2329, 2330), 900)
        self.assertEqual((t.reason, t.exit), ("SL", tk(2330)))
        b, p = self.book()
        t = b.on_bar(self.bar(2352, 2353, 2351, 2352), 900)
        self.assertEqual((t.reason, t.exit), ("TP", tk(2349)))

    def test_sell_exits_on_ask(self):
        b, p = self.book(-1, ref=2343.0, tp=2325.0)  # SL = 2343 + 1 + .2 = 2344.2
        self.assertEqual(p.sl, tk(2344.2))
        self.assertIsNone(b.on_bar(self.bar(2338, 2343.99, 2325.0, 2340, spread=20), 900))  # Bid แตะ TP แต่ Ask ยังไม่ถึง
        self.assertEqual(b.on_bar(self.bar(2338, 2344.0, 2330, 2340, spread=20), 900).reason, "SL")

    def test_slippage_keeps_sl_tp(self):
        b, p = self.book(slip=10)
        self.assertEqual((b.position.fill, b.position.plan.sl, b.position.plan.tp), (tk(2338.3), tk(2331.8), tk(2349)))
        t = b.on_bar(self.bar(2338, 2339, 2331, 2332), 900)
        self.assertEqual(t.exit, tk(2331.7))
        self.assertLess(t.r, -1.0)

    def test_p5_close_and_hold(self):
        flat = T0 + 20 * 3600 + 2700
        b, _ = self.book()
        self.assertIsNone(b.on_bar(self.bar(2338, 2339, 2337, 2338, t=flat - 900), 900))
        t = b.on_bar(self.bar(2337, 2339, 2336, 2338, t=flat), 900)
        self.assertEqual((t.reason, t.exit, t.net < 0), ("P5", tk(2337), True))
        b, _ = self.book(close=None)
        self.assertIsNone(b.on_bar(self.bar(2337, 2339, 2336, 2338, t=flat), 900))
        t = b.on_bar(self.bar(2348, 2350, 2347, 2349, t=T0 + 2 * DAY + 3600), 900)
        self.assertLess(t.swap, 0)

    def test_p6_news_does_not_close(self):
        b, _ = self.book()
        self.assertIsNone(b.on_bar(self.bar(2338, 2345, 2333, 2340), 900))
        self.assertIsNotNone(b.position)


if __name__ == "__main__":
    unittest.main()
