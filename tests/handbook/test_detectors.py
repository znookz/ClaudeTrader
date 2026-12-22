import random
import unittest

from handbook_bot.detectors import DOWN, UNCLEAR, UP, Bar, Series, d5_sweep, d6_fvg, d7_confirm, mirror
from handbook_bot.engine import H1, M15

from .helpers import T0, bar, tk


def series(rows, sec=M15, n=2):
    s = Series(n, sec)
    for k, r in enumerate(rows):
        s.push(bar(k, *r, sec=sec))
    return s


def hl(*pairs):
    """แท่งจาก (high, low) ปิดกลางแท่ง"""
    return [((h + l) / 2, h, l, (h + l) / 2) for h, l in pairs]


class TestD1toD4(unittest.TestCase):
    PEAK = hl((10, 9), (11, 10), (13, 11), (12, 10), (11, 9))

    def test_d1_swing_needs_right_bars_closed(self):
        self.assertEqual(series(self.PEAK[:4]).highs, [])
        s = series(self.PEAK)
        self.assertEqual([(x.idx, x.price) for x in s.highs], [(2, tk(13))])

    def test_d1_equal_high_is_not_swing(self):
        self.assertEqual(series(hl((10, 9), (11, 10), (13, 11), (13, 10), (11, 9), (10, 8))).highs, [])

    def test_d2(self):
        s = Series(2, M15)
        for highs, lows, want in (((1, 2), (1, 2), UP), ((2, 1), (2, 1), DOWN), ((1, 2), (2, 1), UNCLEAR), ((1, 1), (1, 2), UNCLEAR), ((2,), (1, 2), UNCLEAR)):
            s.highs = [type("S", (), {"price": p}) for p in highs]
            s.lows = [type("S", (), {"price": p}) for p in lows]
            self.assertEqual(s.trend(), want)

    def test_d3_wick_is_not_bos_and_first_close_only(self):
        s = series(self.PEAK)
        for k, (row, want) in enumerate([((11, 14, 10, 12.9), False), ((12, 13.5, 11, 13.0), False), ((12, 14, 11, 13.01), True), ((13, 15, 12, 14), False)]):
            s.push(bar(5 + k, *row))
            self.assertEqual(s.first_up[-1] is not None, want, row)

    def test_d5(self):
        self.assertTrue(d5_sweep(bar(0, 10, 11, 8.9, 9.5), tk(9)))
        self.assertFalse(d5_sweep(bar(0, 10, 11, 8.5, 8.9), tk(9)))  # ปิดต่ำกว่าด้วย = ทะลุ
        self.assertFalse(d5_sweep(bar(0, 10, 11, 9.0, 9.5), tk(9)))

    def test_d6(self):
        self.assertEqual(d6_fvg(bar(0, 9, 10, 8, 9), bar(2, 11, 12, 10.5, 11)), (tk(10), tk(10.5)))
        self.assertIsNone(d6_fvg(bar(0, 9, 10, 8, 9), bar(2, 11, 12, 10, 11)))

    def test_d7(self):
        self.assertTrue(d7_confirm(bar(0, 10, 12, 10, 11), 0.5))
        self.assertFalse(d7_confirm(bar(0, 10, 12.02, 10, 11), 0.5))
        self.assertFalse(d7_confirm(bar(0, 11, 11, 10, 10), 0.5))
        self.assertFalse(d7_confirm(bar(0, 10, 10, 10, 10), 0.5))


class TestZones(unittest.TestCase):
    def test_d9_b_handbook_example(self):
        rows = [(2310, 2312, 2306, 2308), (2308, 2309, 2303, 2304.2), (2304.20, 2305.60, 2296.50, 2300.50), (2300.5, 2306, 2299, 2305), (2305, 2309, 2304, 2308)]
        self.assertIsNone(series(rows[:4], H1).zone_b("H1"))
        z = series(rows, H1).zone_b("H1")
        self.assertEqual((z.lo, z.hi), (tk(2296.50), tk(2300.50)))
        self.assertEqual(z.avail_t, T0 + 5 * H1)  # หลังแท่งยืนยัน (แท่งที่ 5) ปิด

    def test_d9_a_only_after_close_beyond(self):
        """ตัวอย่าง 12.4: Swing High O 2330.99 C 2332.85 H 2334.00 → [2332.85, 2334.00]"""
        rows = [(2326, 2328, 2325, 2327), (2327, 2331.5, 2326, 2330.99), (2330.99, 2334.00, 2330, 2332.85), (2332.8, 2333, 2328, 2329),
                (2329, 2330, 2327.0, 2328), (2328, 2334.5, 2327.5, 2333.9)]
        s = series(rows, H1)
        self.assertIsNone(s.zone_a("H1"))  # ไส้เลยแต่ปิดไม่เลย
        s.push(bar(6, 2333.9, 2336, 2333, 2335.20, sec=H1))
        z = s.zone_a("H1")
        self.assertEqual((z.lo, z.hi, z.avail_t), (tk(2332.85), tk(2334.00), T0 + 7 * H1))

    BREAK = [(9.5, 10, 9, 9.5), (10, 11, 9.5, 10.5), (11, 13, 10.5, 12), (11, 12, 10, 11), (10.5, 11, 9.5, 10.8)]

    def test_d10_without_d2_and_needs_break_in_middle(self):
        s = series(self.BREAK)
        self.assertEqual(s.trend(), UNCLEAR)
        s.push(bar(5, 10.8, 14, 10.7, 13.8))
        self.assertIsNone(s.d10_zone())  # แท่งที่ 3 ยังไม่ปิด
        s.push(bar(6, 13.8, 15, 11.5, 14.5))
        z = s.d10_zone()
        self.assertEqual((z.lo, z.hi, z.avail_t), (tk(11), tk(11.5), T0 + 7 * M15))
        s.push(bar(7, 14.5, 18, 14.4, 17.8))
        s.push(bar(8, 17.8, 19, 15.5, 18))  # มีช่องว่าง แต่แท่งกลางไม่ใช่การปิดทะลุ Swing ครั้งแรก
        self.assertIsNone(s.d10_zone())

    def test_d10_overlap_no_zone(self):
        s = series(self.BREAK)
        s.push(bar(5, 10.8, 14, 10.7, 13.8))
        s.push(bar(6, 13.8, 15, 11.0, 14.5))
        self.assertIsNone(s.d10_zone())


class TestNoLookAhead(unittest.TestCase):
    def test_incremental_equals_truncated(self):
        rnd, rows, p = random.Random(7), [], 10000
        for k in range(600):
            o = p
            p += rnd.randint(-60, 60)
            rows.append(Bar(T0 + k * M15, o, max(o, p) + rnd.randint(0, 30), min(o, p) - rnd.randint(0, 30), p))

        def state(s):
            return ([(x.idx, x.price) for x in s.highs], [(x.idx, x.price) for x in s.lows], s.trend(), s.zone_a("H1"), s.zone_b("H1"), s.d10_zone())

        live, snaps = Series(2, M15), []
        for b in rows:
            live.push(b)
            snaps.append(state(live))
        for cut in (5, 57, 233, 418, 599):
            s = Series(2, M15)
            for b in rows[:cut + 1]:
                s.push(b)
            self.assertEqual(state(s), snaps[cut])

    def test_mirror_swaps_highs_and_lows(self):
        a, b = Series(2, M15), Series(2, M15)
        for k, r in enumerate(TestD1toD4.PEAK):
            a.push(bar(k, *r))
            b.push(mirror(bar(k, *r)))
        self.assertEqual([x.price for x in a.highs], [-x.price for x in b.lows])


if __name__ == "__main__":
    unittest.main()
