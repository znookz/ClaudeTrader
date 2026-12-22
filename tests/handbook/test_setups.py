import unittest

from handbook_bot.detectors import d7_confirm
from handbook_bot.engine import FAIL_G4, FAIL_G8, H1, H4, M5, M15, Engine
from handbook_bot.risk import ContractSpec, Ledger, Quote, price_order

from .helpers import BUY_ROWS, CONFIRM, SWEEP, T0, Gate, Rig, bar, flip, rules, tk
from .test_risk import policy

SPEC = ContractSpec(0.01, 1.0, 0.01, 100, 0.01)
ZONE = (2332.85, 2334.00)
QUIET = (2336.4, 2336.9, 2335.5, 2336.3)


def buy_rig(**kw):
    r = Rig(**kw)
    r.zone("H1a", *ZONE)
    return r.push(*BUY_ROWS)


def order(sig, close, spread=0.0, balance=10000):
    d = sig.dir
    q = Quote(tk(close), tk(close) + tk(spread))
    plan, codes = price_order(sig, q, policy(), SPEC, Ledger(balance, 0, balance))
    return d, plan, codes


class TestBuySell(unittest.TestCase):
    def test_handbook_buy(self):
        r = buy_rig().push(SWEEP, CONFIRM)
        self.assertEqual(len(r.signals), 1)
        s = r.signals[0]
        _, p, codes = order(s, 2338.20)
        self.assertEqual((s.setup, p.entry, p.sl, p.tp, codes), (1, tk(2338.20), tk(2331.80), tk(2349.00), []))
        self.assertAlmostEqual(p.rr, 1.69, places=2)

    def test_mirrored_sell_with_spread(self):
        r = Rig(h4=-1, h1=-1)
        r.zone("H1a", 2345.15 - 0.15 - 1.0 + 0.0, 2345.15, d=-1)
        pivot = 2339
        r = Rig(h4=-1, h1=-1)
        lo, hi = 2 * pivot - ZONE[1], 2 * pivot - ZONE[0]
        r.zone("H1a", lo, hi, d=-1)
        r.push(*flip(BUY_ROWS + [SWEEP, CONFIRM], pivot))
        s = r.signals[0]
        self.assertEqual((s.setup, s.dir), (2, -1))
        _, p, _ = order(s, 2 * pivot - 2338.20, spread=0.30)
        self.assertEqual(p.sl, tk(2 * pivot - 2332.80 + 1.00 + 0.30))  # G2: + BUFFER + Spread
        self.assertEqual(p.tp, tk(2 * pivot - 2349.00))
        self.assertIn("S4", r.codes("progress"))

    def test_g2_handbook_sell_sl(self):
        from handbook_bot.engine import Signal
        s = Signal(2, -1, T0, -tk(2355.60), -tk(2340.00), [], "fvg", "x")
        _, p, _ = order(s, 2350.40, spread=0.30)
        self.assertEqual(p.sl, tk(2356.90))
        _, p, _ = order(s, 2350.40)
        self.assertEqual(p.sl, tk(2356.60))
        self.assertAlmostEqual(p.rr, 1.68, places=2)

    def test_g2_lower_wick_after_sweep_moves_sl_not_cancel(self):
        r = buy_rig().push(SWEEP, (2336.5, 2336.9, 2332.50, 2336.6), CONFIRM)
        s = r.signals[0]
        self.assertEqual(s.sl_ref, tk(2332.50))
        self.assertEqual(s.notes["sweep_t"], T0 + 14 * M15)  # แท่ง Sweep แรกของแผน

    def test_no_sweep_no_entry(self):
        r = buy_rig()
        r.e.views[1].zones["H1a"].hi = tk(2335.0)
        r.push((2336.2, 2336.8, 2334.7, 2336.5), CONFIRM)
        self.assertEqual(r.signals, [])

    def test_cancel_a_close_below_zone(self):
        r = buy_rig().push(SWEEP, (2336, 2336.2, 2332.0, 2332.84), CONFIRM)
        self.assertEqual(r.signals, [])
        self.assertIn("B:ยกเลิก(ก)", r.codes("cancel"))

    def test_cancel_b_h1_close(self):
        r = buy_rig().push(SWEEP)
        r.e.views[1].h1_break = True
        r.push(CONFIRM)
        self.assertEqual((r.signals, r.codes("cancel")), ([], ["B:ยกเลิก(ข)"]))

    def test_cancel_f_close_below_sweep_low(self):
        r = Rig()
        r.zone("H1a", 2330.0, 2334.0)
        r.push(*BUY_ROWS, SWEEP, (2336, 2336.2, 2332.0, 2332.7), CONFIRM)
        self.assertEqual((r.signals, r.codes("cancel")), ([], ["B:ยกเลิก(ฉ)"]))

    def test_g5_twelve_ok_thirteen_not(self):
        quiet = [(2336.4, 2336.9, 2335.5, 2336.3)] * 11
        self.assertEqual(len(buy_rig().push(SWEEP, *quiet, CONFIRM).signals), 1)
        r = buy_rig().push(SWEEP, *quiet, quiet[0], CONFIRM)
        self.assertEqual(r.signals, [])
        self.assertIn("B:ยกเลิก(ค)", r.codes("cancel"))

    def test_g6_first_break_fails_d7_then_same_swing_unusable(self):
        weak = (2337.5, 2339.0, 2336.0, 2337.9)
        self.assertFalse(d7_confirm(bar(0, *weak), 0.5))
        r = buy_rig().push(SWEEP, weak, (2337.0, 2338.6, 2336.9, 2338.5))
        self.assertEqual(r.signals, [])
        self.assertIn("G6:B5", r.codes("progress"))

    def test_tp_must_be_confirmed_swing(self):
        r = Rig().push(*BUY_ROWS[:4])
        r.zone("H1a", *ZONE)  # โซนเริ่มใช้หลังยอด 2349 → High สูงสุดในช่วงคือแท่งแรกที่ไม่ใช่ Swing
        r.push(*BUY_ROWS[4:], SWEEP, CONFIRM)
        self.assertEqual((r.signals, r.codes("cancel")), ([], ["B:TP ไม่ใช่ Swing"]))

    def test_b2_zone_priority_and_others_used(self):
        r = Rig()
        r.zone("FVG", 2331.67, 2333.65, origin=5)
        b = r.zone("H1b", 2332.0, 2333.5, origin=6)
        r.zone("H1a", *ZONE)
        r.push(*BUY_ROWS, SWEEP, CONFIRM)
        self.assertEqual([s.zone_kind for s in r.signals], ["a"])
        self.assertEqual(r.codes("used").count("B2:แท่งเดียวกันเข้าหลายโซน"), 2)
        self.assertEqual(b.state, "used")

    def test_d8_ignores_bars_before_available(self):
        r = Rig()
        r.zone("H1a", *ZONE, avail=15)
        r.push(*BUY_ROWS, SWEEP)
        self.assertEqual(r.e.views[1].pullbacks, [])

    def test_direction_at_start(self):
        r = buy_rig()
        r.direction(1, 0)
        r.push(SWEEP)
        r.direction(1, 1)
        r.push((2336, 2336.5, 2333.0, 2336.2), CONFIRM)  # ทิศกลับมาแล้วแต่โซนใช้ไม่ได้อีก
        self.assertEqual((r.signals, r.e.views[1].zones["H1a"].state), ([], "used"))

    def test_direction_at_confirm_and_between(self):
        r = buy_rig().push(SWEEP)
        r.direction(1, -1)
        r.push(CONFIRM)
        self.assertEqual((r.signals, r.codes("cancel")), ([], ["B:12.4"]))
        r = buy_rig().push(SWEEP)
        r.direction(1, 0)
        r.push(QUIET)
        r.direction(1, 1)
        self.assertEqual(len(r.push(CONFIRM).signals), 1)

    def test_direction_table(self):
        for h4, h1, trend, rev in ((1, 1, True, False), (1, 0, False, True), (1, -1, False, True), (0, 1, False, False), (-1, -1, False, False)):
            v = Rig(h4, h1).e.views[1]
            self.assertEqual((v.dir_trend, v.dir_reversal), (trend, rev))
        self.assertTrue(Rig(-1, 1).e.views[-1].dir_reversal)

    def test_g8_fail_ends_plan(self):
        r = buy_rig(gate=Gate(FAIL_G8)).push(SWEEP, CONFIRM, (2338.2, 2341, 2338, 2340.8))
        self.assertEqual((len(r.signals), r.e.views[1].pullbacks), (1, []))

    def test_p3_position_open_uses_zone(self):
        r = buy_rig(gate=Gate(busy=True)).push(SWEEP, CONFIRM)
        self.assertEqual((r.signals, r.codes("cancel")), ([], ["P3"]))
        self.assertEqual(r.e.views[1].zones["H1a"].state, "used")

    def test_g7_replaced_zone(self):
        """โซนเก่าที่ยังไม่ถูกเข้าเลิกใช้ แผนที่เข้าแล้วเดินต่อ"""
        from handbook_bot.detectors import Zone
        v = buy_rig()
        old, view = v.e.views[1].zones["H1a"], v.e.views[1]
        new = Zone("H1", "a", 99, tk(2350), tk(2351), T0)
        view._set_zone("H1a", new)
        self.assertEqual(old.state, "retired")
        r = buy_rig().push(SWEEP)
        r.e.views[1]._set_zone("H1a", Zone("H1", "a", 99, tk(2300), tk(2301), T0))
        self.assertEqual(len(r.push(CONFIRM).signals), 1)

    def test_used_zone_never_comes_back(self):
        from handbook_bot.detectors import Zone
        r = buy_rig().push(SWEEP, CONFIRM)
        v = r.e.views[1]
        used = v.zones["H1a"]
        v._set_zone("H1a", Zone("H1", "a", 99, 1, 2, T0))
        again = Zone("H1", "a", used.origin_t, used.lo, used.hi, T0)
        v._set_zone("H1a", again)
        self.assertEqual(again.state, "used")


def breakout_rows(touches=(2396.00, 2395.80, 2395.90), low=2386.00, hl=2392.80):
    """ตัวอย่าง 12.7: แตะ 3 ครั้ง กรอบ 20 แท่ง Low 2386 HL 2392.80"""
    def b(h, l, up=True):
        m = (h + l) / 2
        return (m - .2, h, l, m + .2) if up else (m + .2, h, l, m - .2)
    a, c, e = touches
    return [b(2391, 2388), b(2393, 2389), b(a, 2391), b(2394, 2390), b(2392, 2388), b(2390, low), b(2391, 2387), b(2393, 2389),
            b(2394.5, 2390), b(c, 2391.5), b(2394.6, 2391), b(2394, 2390.5), b(2393.5, 2390), b(2394, 2390.6), b(2394.4, 2391.2),
            b(2394.6, 2393.1), b(2394.8, 2393.0), b(2394.9, hl), b(e, 2393.2), b(2395.2, 2393.4), b(2395.0, 2393.6)]


BREAK = (2393.8, 2397.4, 2393.35, 2397.20)


class TestBreakout(unittest.TestCase):
    def test_handbook_breakout(self):
        r = Rig().push(*breakout_rows(), (2394.4, 2396.3, 2393.7, 2394.5), BREAK)  # ไส้แทงแล้วปิดต่ำกว่า = รอต่อ
        s = r.signals[0]
        _, p, codes = order(s, 2397.20)
        self.assertEqual((s.setup, p.sl, p.tp, codes), (3, tk(2391.80), tk(2406.00), []))
        self.assertAlmostEqual(p.rr, 1.63, places=2)
        self.assertEqual(r.e.views[1].retests, [])  # เปิดออเดอร์แล้ว ไม่มี Retest

    def test_g4_g8_fail_starts_retest(self):
        for why in (FAIL_G4, FAIL_G8):
            r = Rig(gate=Gate(why)).push(*breakout_rows(), BREAK)
            self.assertEqual(len(r.e.views[1].retests), 1)

    def test_p3_uses_level(self):
        r = Rig(gate=Gate(busy=True)).push(*breakout_rows(), BREAK)
        self.assertEqual(r.e.views[1].retests, [])
        self.assertIsNotNone(r.e.views[1].level_used(tk(2396.00), r.k - 1))

    def test_g6_weak_break_kills_level(self):
        r = Rig().push(*breakout_rows(), (2395.9, 2399, 2394, 2396.5), (2396.5, 2399, 2396.4, 2398.9))
        self.assertEqual((r.signals, r.e.views[1].retests), ([], []))
        self.assertIn("G6:K4/T3 ไม่ผ่าน D7", r.codes("used"))

    def test_wrong_direction_kills_level(self):
        r = Rig(h1=0).push(*breakout_rows(), BREAK)
        self.assertIn("12.4:แท่งทะลุสวนทิศ H4/H1", r.codes("used"))
        self.assertEqual(r.e.views[1].retests, [])

    def test_frame_broken(self):
        r = Rig().push(*breakout_rows(), (2394, 2394.2, 2391, 2392.0), (2392, 2395, 2391.8, 2394.8), BREAK)
        self.assertEqual(r.signals, [])
        self.assertIn("K:ยกเลิก(ข) กรอบเสียทรง", r.codes("used"))

    def short_frame(self, busy=False):
        rows = breakout_rows()
        r = Rig(gate=Gate(busy=busy)).push(*rows[:2], *rows[2:4], rows[4], rows[5], rows[6], rows[7], rows[8], rows[9], rows[10], rows[11])
        return r.push((2393, 2397, 2392.8, 2396.9))  # 10 แท่งหลังจุดแตะแรก

    def test_k3_short_frame_goes_to_retest_even_when_busy(self):
        for busy in (False, True):
            r = self.short_frame(busy)
            self.assertEqual((r.signals, len(r.e.views[1].retests)), ([], 1))

    def test_buy_beats_breakout_and_level_is_used(self):
        """G7: ครบ 2 Setup ที่แท่งเดียวกัน แม้ Setup ที่เลือกไม่ผ่าน G4 ก็ไม่ใช้อีก Setup แทน"""
        from handbook_bot.engine import Candidate
        r = Rig(gate=Gate(FAIL_G4)).push(*breakout_rows())
        v = r.e.views[1]
        z = r.zone("H1a", 2380, 2381)
        fake = Candidate(v.signal(1, 1, 2, "a", z.id, 0), type("P", (), {"zone": z})(), 0)
        real = v._start_pullbacks
        v._start_pullbacks = lambda b: None
        orig = v.on_m15
        v.on_m15 = lambda b: orig(b) + [fake]
        r.push(BREAK)
        self.assertEqual([s.setup for s in r.signals], [1])
        self.assertEqual(v.retests, [])
        self.assertIn("G7:แพ้ลำดับ Setup", r.codes("cancel"))

    def test_same_level_tolerance_and_lookback(self):
        v = Rig().push(*breakout_rows()).e.views[1]
        v.use_level(tk(2396.00), 100, "x")
        self.assertIsNotNone(v.level_used(tk(2396.50), 148))
        self.assertIsNone(v.level_used(tk(2396.51), 148))
        self.assertIsNone(v.level_used(tk(2396.50), 149))


def retest_rows():
    """ตัวอย่าง 12.8 (ฝั่ง Sell): แนวรับ 2424.00/2424.30 กรอบสูง 10 แท่งทะลุปิด 2421.60 Swing High 2430.00"""
    def b(h, l):
        m = (h + l) / 2
        return (m + .2, h, l, m - .2)
    return [b(2432, 2428), b(2430, 2426), b(2428, 2424.00), b(2430, 2425.5), b(2432, 2427), b(2434.00, 2429), b(2432, 2428), b(2431, 2426.5),
            b(2429, 2425.4), b(2428, 2424.30), b(2428.6, 2425.2), b(2429.2, 2425.6), b(2430.00, 2426), b(2428.8, 2425.8), b(2428, 2425),
            (2425.8, 2426.0, 2421.2, 2421.60)]


DRIFT = [(2421.6, 2422.6, 2420.5, 2421.4)] * 3 + [(2421.4, 2423.2, 2421.2, 2423.0)]
TOUCH = (2423.0, 2424.60, 2422.80, 2423.9)
REJECT = (2423.6, 2424.0, 2421.6, 2421.80)


class TestRetest(unittest.TestCase):
    def rig(self, status=FAIL_G4):
        return Rig(-1, -1, gate=Gate(status)).push(*retest_rows())

    def test_handbook_breakout_fails_then_retest(self):
        r = self.rig()
        s = r.signals[0]
        _, p, codes = order(s, 2421.60)
        self.assertEqual((s.setup, s.dir, p.sl, p.tp), (3, -1, tk(2431.00), tk(2414.00)))
        self.assertAlmostEqual(p.rr, 0.81, places=2)
        self.assertIn("G4:RR ต่ำกว่าเกณฑ์", codes)
        r.push(*DRIFT, TOUCH, REJECT)
        s = r.signals[1]
        _, p, codes = order(s, 2421.80)
        self.assertEqual((s.setup, p.sl, p.tp, codes), (4, tk(2425.60), tk(2414.00), []))
        self.assertAlmostEqual(p.rr, 2.05, places=2)

    def test_no_retest_when_breakout_opened(self):
        r = self.rig("OPENED").push(*DRIFT, TOUCH, REJECT)
        self.assertEqual([s.setup for s in r.signals], [3])

    def test_level_only_once_after_retest(self):
        r = self.rig().push(*DRIFT, TOUCH, REJECT)
        v = r.e.views[-1]
        self.assertEqual(v.retests, [])
        self.assertIsNotNone(v.level_used(-tk(2424.00), r.k))

    def test_cancels(self):
        still = (2421.6, 2422.6, 2420.5, 2421.4)
        weak = (2423.0, 2424.2, 2422.0, 2423.4)
        for rows, code in (
            ([(2422, 2425, 2421.9, 2424.51)], "T:ยกเลิก(ก)"),
            ([still] * 12, "T:ยกเลิก(ข)"),
            (DRIFT + [TOUCH] + [weak] * 12, "T:ยกเลิก(ค)"),
            ([(2421, 2421.2, 2414.0, 2415)], "T:ยกเลิก(ง)"),
        ):
            r = self.rig().push(*rows)
            self.assertEqual(r.codes("cancel")[-1], code)
            self.assertEqual(r.e.views[-1].retests, [])

    def test_touch_on_twelfth_bar_still_ok(self):
        still = (2421.6, 2422.6, 2420.5, 2421.4)
        self.assertEqual(len(self.rig().push(*[still] * 11, TOUCH).e.views[-1].retests), 1)

    def test_direction_at_rejection(self):
        r = self.rig().push(*DRIFT, TOUCH)
        r.direction(-1, 1)
        r.push(REJECT)
        self.assertEqual(r.codes("cancel")[-1], "T:12.4")


REV = [  # ตัวอย่าง 12.9: LH 2329 → SL 2318 → LH 2305?? → LL 2299.20
    (2322, 2324, 2320, 2323), (2323, 2327, 2322, 2326), (2326, 2329.00, 2325, 2326), (2326, 2327, 2321, 2322), (2322, 2323, 2319, 2320),
    (2320, 2321, 2318.00, 2320.5), (2320.5, 2322.5, 2319, 2320), (2320, 2321.8, 2318.6, 2319), (2319, 2320, 2312, 2313), (2313, 2314, 2305, 2306),
    (2306, 2307, 2299.8, 2300.8), (2300.8, 2303, 2299.20, 2302), (2302, 2304, 2300.5, 2303), (2303, 2305.00, 2301.5, 2303), (2303, 2304, 2301, 2301.8),
    (2301.8, 2303, 2300.3, 2301.0),
]
REV_SWEEP = (2301.0, 2301.6, 2297.40, 2300.80)
REV_BEFORE = (2300.8, 2303.10, 2300.4, 2302.9)
REV_CHOCH = (2302.9, 2308.0, 2302.7, 2307.60)
REV_THIRD = (2307.6, 2311.00, 2306.40, 2310.0)
REV_DRIFT = [(2310, 2310.6, 2307.5, 2308.4), (2308.4, 2309.8, 2307.0, 2307.4)]
REV_RETURN = (2307.4, 2308.40, 2305.20, 2306.0)
REV_CONFIRM = (2306.0, 2309.0, 2305.00, 2308.80)


class TestReversal(unittest.TestCase):
    def rig(self, h1=-1, **kw):
        r = Rig(1, h1, **kw)
        r.zone("H4b", 2296.50, 2300.50)
        return r.push(*REV)

    def test_handbook_reversal(self):
        r = self.rig().push(REV_SWEEP, REV_BEFORE, REV_CHOCH, REV_THIRD, *REV_DRIFT, REV_RETURN, REV_CONFIRM)
        self.assertEqual(len(r.signals), 1, r.codes())
        s = r.signals[0]
        _, p, codes = order(s, 2308.80)
        self.assertEqual((s.setup, p.sl, p.tp, codes), (5, tk(2296.40), tk(2329.00), []))
        self.assertAlmostEqual(p.rr, 1.63, places=2)
        _, _, codes = order(s, 2308.80, balance=1000)
        self.assertEqual(codes, ["G4:Lot ต่ำกว่าขั้นต่ำ"])

    def test_v6_first_return_bar_can_confirm(self):
        r = self.rig().push(REV_SWEEP, REV_BEFORE, REV_CHOCH, REV_THIRD, (2308.4, 2311.8, 2305.9, 2311.5))
        self.assertEqual(len(r.signals), 1)

    def test_v4_choch_needs_no_d7(self):
        weak = (2306.0, 2308.0, 2302.7, 2306.5)
        r = self.rig().push(REV_SWEEP, REV_BEFORE, weak, REV_THIRD)
        self.assertIn("V4", r.codes("progress"))
        self.assertIsNotNone(r.e.views[1].reversals[0].fvg)

    def test_no_fvg(self):
        r = self.rig().push(REV_SWEEP, REV_BEFORE, REV_CHOCH, (2307.6, 2309, 2303.1, 2308))
        self.assertEqual(r.codes("cancel"), ["V5:ไม่มี FVG"])

    def test_cancel_a_and_timeout(self):
        r = self.rig().push(REV_SWEEP, (2300.8, 2301, 2296, 2297.0))
        self.assertEqual(r.codes("cancel"), ["V:ยกเลิก(ก)"])
        quiet = (2301, 2302.5, 2300, 2301.2)
        r = self.rig().push(REV_SWEEP, *[quiet] * 12)
        self.assertEqual(r.codes("cancel"), ["V:ยกเลิก(ค)V4"])

    def test_n17_zone_or_sweep(self):
        r = self.rig(h1=1).push(REV_SWEEP)
        self.assertEqual(r.e.views[1].zones["H4b"].state, "used")
        r = self.rig(h1=1, n17="sweep").push(REV_SWEEP)
        self.assertEqual(r.e.views[1].zones["H4b"].state, "fresh")

    def test_h1_turning_up_cancels_at_confirm(self):
        r = self.rig().push(REV_SWEEP, REV_BEFORE, REV_CHOCH, REV_THIRD, *REV_DRIFT, REV_RETURN)
        r.direction(1, 1)
        r.push(REV_CONFIRM)
        self.assertEqual(r.signals, [])
        self.assertIn("V:12.4", r.codes("cancel"))

    def test_new_fvg_rules(self):
        """FVG ใหม่ก่อนราคากลับเข้า = ยกเลิก · แท่งเดียวกับที่กลับเข้า หรือหลังจากนั้น = เดินต่อ"""
        from handbook_bot.detectors import Zone
        new = Zone("M15", "fvg", 1, 0, 1, 0)
        for case, cancelled in (("before", True), ("same", False), ("after", False)):
            r = self.rig().push(REV_SWEEP, REV_BEFORE, REV_CHOCH, REV_THIRD)
            v = r.e.views[1]
            if case == "after":
                r.push(REV_RETURN)
            v.m15.d10_zone = lambda: new
            r.push(REV_DRIFT[0] if case == "before" else REV_RETURN)
            self.assertEqual("V:ยกเลิก(ข)" in r.codes("cancel"), cancelled, case)


class TestFvgZone(unittest.TestCase):
    def test_new_fvg_replaces_and_plain_bos_does_not(self):
        from handbook_bot.detectors import Zone
        r = Rig().push((10, 11, 9, 10))
        v = r.e.views[1]
        z1 = r.zone("FVG", 1, 2, origin=1)
        r.push((10, 11, 9, 10))
        self.assertEqual(z1.state, "fresh")
        v.m15.d10_zone = lambda: Zone("M15", "fvg", 2, tk(3), tk(4), T0 + 99 * M15)
        r.push((10, 11, 9, 10))
        self.assertEqual((z1.state, v.zones["FVG"].origin_t), ("retired", 2))

    def test_close_beyond_far_edge_kills_wick_does_not(self):
        for close, alive in ((2333.0, True), (2331.0, False)):
            r = Rig().push(*BUY_ROWS)
            r.zone("FVG", 2332, 2334)
            r.push((2336, 2336.5, 2330.5, close))
            self.assertEqual(bool(r.e.views[1].pullbacks), alive)


class TestM5(unittest.TestCase):
    """ตัวอย่าง 12.10"""
    B5 = (2336.5, 2340.6, 2336.0, 2340.40)

    def rig(self, status="OPENED"):
        r = Rig(gate=Gate(status), m5_mode=True)
        r.zone("H1a", *ZONE)
        r.push(*BUY_ROWS)
        return r

    def m5(self, r, k, row):
        r.e.on_m5(bar(k, *row, sec=M5), r.gate)

    def feed_sweep(self, r):
        k0 = 14 * 3  # แท่ง M5 แรกของแท่ง Sweep M15
        pre = [(2335.6, 2336.0, 2335.2, 2335.7), (2335.7, 2336.1, 2335.3, 2335.8), (2335.8, 2336.40, 2335.4, 2336.2)]
        for n, row in enumerate(pre):
            self.m5(r, k0 - 3 + n, row)
        self.m5(r, k0, (2336.2, 2336.3, 2333.5, 2334.0))
        self.m5(r, k0 + 1, (2334.0, 2335.0, 2332.80, 2334.8))
        r.push(SWEEP)
        self.m5(r, k0 + 2, (2334.8, 2336.35, 2334.5, 2336.2))
        return k0 + 3

    def test_enters_before_b5(self):
        r = self.rig()
        k = self.feed_sweep(r)
        self.assertEqual(r.signals, [])
        self.m5(r, k, (2336.0, 2337.1, 2335.9, 2337.00))
        s = r.signals[0]
        _, p, codes = order(s, 2337.00)
        self.assertEqual((s.from_m5, p.sl, p.tp, codes), (True, tk(2331.80), tk(2349.00), []))
        self.assertAlmostEqual(p.rr, 2.31, places=2)
        r.push(self.B5)
        self.assertEqual(len(r.signals), 1)  # แผนหนึ่งเข้าได้ครั้งเดียว

    def test_normal_mode_same_data_fails_rr(self):
        r = buy_rig().push(SWEEP, self.B5)
        _, p, codes = order(r.signals[0], 2340.40)
        self.assertAlmostEqual(p.rr, 1.00, places=2)
        self.assertIn("G4:RR ต่ำกว่าเกณฑ์", codes)

    def test_g4_keeps_plan_same_swing_not_reused_g8_cancels(self):
        r = self.rig(FAIL_G4)
        k = self.feed_sweep(r)
        self.m5(r, k, (2336.0, 2337.1, 2335.9, 2337.00))
        self.m5(r, k + 1, (2337.0, 2337.9, 2336.9, 2337.8))
        self.assertEqual((len(r.signals), len(r.e.views[1].pullbacks)), (1, 1))
        r.push(self.B5)
        self.assertEqual(([s.from_m5 for s in r.signals], r.e.views[1].pullbacks), ([True, False], []))
        r = self.rig(FAIL_G8)
        self.m5(r, self.feed_sweep(r), (2336.0, 2337.1, 2335.9, 2337.00))
        self.assertEqual(r.e.views[1].pullbacks, [])


class TestTimeframes(unittest.TestCase):
    def test_zone_without_m15_coverage_is_unverifiable(self):
        e = Engine(rules())
        for k, row in enumerate([(10, 12, 8, 11), (11, 12, 7, 10), (10, 11, 5, 9), (9, 12, 7, 11), (11, 13, 8, 12)]):
            e.on_h4(bar(k, *row, sec=H4, t0=T0 - 10 * H4))
        self.assertEqual(e.views[1].zones["H4b"].state, "unverifiable")

    def test_h1_break_flag_is_one_step(self):
        r = Rig()
        for k, row in enumerate([(10, 12, 8, 11), (11, 12, 7, 10), (10, 11, 5, 9), (9, 12, 7, 11), (11, 13, 8, 12), (12, 12, 4, 4.5)]):
            r.e.on_h1(bar(k, *row, sec=H1))
        self.assertTrue(r.e.views[1].h1_break)
        r.push((10, 11, 9, 10))
        self.assertFalse(r.e.views[1].h1_break)


if __name__ == "__main__":
    unittest.main()
