import random
import unittest
from decimal import Decimal

from handbook_bot import config
from handbook_bot.engine import FAIL_G4, M15, Engine, Outcome
from handbook_bot.risk import ContractSpec, Ledger, Quote, price_order

from .helpers import CONFIRM, SWEEP, T0, Gate, Rig, bar, rules, tk
from .test_risk import policy
from .test_setups import buy_rig

SPEC = ContractSpec(0.01, 1.0, 0.01, 100, 0.01)
RR = Decimal("1.5")
# FVG ฝั่ง Buy [2001, 2002] จากแท่ง 0-2
GAP_ROWS = [(2000, 2001, 1999, 2000.5), (2000.5, 2004, 2000.4, 2003.8), (2003.8, 2005, 2002, 2004.5)]
TOUCH = (2004.5, 2004.6, 2001.5, 2002.2)
OK = (2002.0, 2005.2, 2001.8, 2005.0)


def gap_rig(**kw):
    return Rig(gate=Gate(FAIL_G4), enabled_setups=(6,), tp_rr=RR, **kw)


class TestTpRr(unittest.TestCase):
    def test_tp_is_multiple_of_risk_and_ignores_h1_swings(self):
        s = buy_rig(tp_rr=RR).push(SWEEP, CONFIRM).signals[0]
        s.obstacles = [tk(2338.50)]
        for d_spread in (0.0, 0.2):
            p, codes = price_order(s, Quote(tk(2338.20), tk(2338.20 + d_spread)), policy(rules=rules(tp_rr=RR)), SPEC, Ledger(10000, 0, 10000))
            self.assertEqual((codes, p.sl), ([], tk(2331.80)))
            self.assertEqual(p.tp - p.entry, -(-3 * (p.entry - p.sl) // 2))

    def test_default_config_is_still_the_book(self):
        r = config.rules_from(config.load(), 0.001)
        self.assertEqual((r.tp_rr, r.enabled_setups), (None, (1, 2, 3, 4, 5)))
        self.assertEqual(config.rules_from(config.load(variant="fvg_daily"), 0.001).enabled_setups, (6,))


class TestGapSetup(unittest.TestCase):
    def test_touch_then_confirm(self):
        r = gap_rig().push(*GAP_ROWS, TOUCH, OK)
        self.assertEqual([(s.setup, s.sl_ref, s.t) for s in r.signals], [(6, tk(2001.5), T0 + 5 * M15)])

    def test_used_once_cancel_and_direction(self):
        self.assertEqual(len(gap_rig().push(*GAP_ROWS, TOUCH, OK, TOUCH, OK).signals), 1)
        self.assertEqual(gap_rig().push(*GAP_ROWS, (2004, 2004.1, 2000, 2000.9), OK).signals, [])
        self.assertEqual(gap_rig(h4=-1, h1=0).push(*GAP_ROWS, TOUCH, OK).signals, [])
        self.assertEqual(gap_rig(h1=0).push(*GAP_ROWS, TOUCH, OK).signals, [])
        self.assertEqual(len(gap_rig(h1=0, gap_direction="h4").push(*GAP_ROWS, TOUCH, OK).signals), 1)

    def test_h4_bos_direction_is_symmetric(self):
        r = Rig()
        seen = set()
        rnd, p = random.Random(2), 200000
        for k in range(400):
            o = p
            p += rnd.randint(-900, 900)
            r.e.on_h4(bar(k, o / 100, (max(o, p) + rnd.randint(1, 200)) / 100, (min(o, p) - rnd.randint(1, 200)) / 100, p / 100, sec=14400))
            up, dn = r.e.views[1], r.e.views[-1]
            self.assertEqual(up.h4_bos, -dn.h4_bos)
            if up.h4.highs and p > up.h4.highs[-1].price:
                self.assertEqual(up.h4_bos, 1)
            seen.add(up.h4_bos)
        self.assertEqual(seen, {0, 1, -1})

    def test_matches_direct_definition(self):
        """เทียบกับการไล่ตามนิยามตรง ๆ บนราคาสุ่ม ทั้งสองฝั่ง"""
        rnd, p, rows = random.Random(5), 200000, []
        for _ in range(8000):
            o = p
            p += rnd.randint(-150, 150)
            rows.append((o / 100, (max(o, p) + rnd.randint(0, 50)) / 100, (min(o, p) - rnd.randint(0, 50)) / 100, p / 100))
        for d in (1, -1):
            r = Rig(h4=d, h1=d, gate=Gate(FAIL_G4), enabled_setups=(6,), tp_rr=RR)
            r.push(*rows)
            q = [tuple(d * tk(x) for x in (o, *((h, lo) if d > 0 else (lo, h)), c)) for o, h, lo, c in rows]
            gaps = [(i, q[i - 2][1], q[i][2]) for i in range(2, len(q)) if q[i][2] > q[i - 2][1]]
            want = []
            for n, (g, lo, hi) in enumerate(gaps):
                end = gaps[n + 1][0] if n + 1 < len(gaps) else len(q) - 1
                t = next((k for k in range(g + 1, end + 1) if q[k][2] <= hi), None)
                for k in range(t, min(t + 12, len(q) - 1) + 1) if t is not None else ():
                    o, h, low, c = q[k]
                    if c < lo:
                        break
                    if low <= hi and c > q[k - 1][1] and c > o and (c - o) >= 0.5 * (h - low):
                        want.append((T0 + (k + 1) * M15, min(x[2] for x in q[t:k + 1])))
                        break
            got = [(s.t, s.sl_ref) for s in r.signals]
            self.assertGreater(len(got), 100)
            first = {}  # สองแผนยืนยันที่แท่งเดียวกัน: ใช้แผนที่เริ่มก่อน (G7)
            for t, ref in want:
                first.setdefault(t, ref)
            self.assertEqual(sorted(got), sorted(first.items()))


if __name__ == "__main__":
    unittest.main()
