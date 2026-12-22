import random
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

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

    def test_live_overrides_never_reach_backtest(self):
        bt, live, book = config.load(variant="multi"), config.load(live=True), config.load()
        self.assertEqual(live["run"]["live_variant"], "multi")
        self.assertEqual(bt["rules"], live["rules"])
        self.assertEqual((bt["risk"], bt["files"], bt["run"]), (book["risk"], book["files"], book["run"]))
        self.assertEqual((live["risk"]["risk_pct"], live["run"]["mode"]), (0.25, "demo"))
        self.assertNotIn(live["run"]["magic"], (book["run"]["magic"], 20260101, 20260102))
        self.assertNotEqual(live["files"]["runtime_dir"], book["files"]["runtime_dir"])
        base = config.ROOT / book["files"]["runtime_dir"] / book["files"]["stop_file"]
        self.assertEqual((config.ROOT / live["files"]["runtime_dir"] / live["files"]["stop_file"]).resolve(), base.resolve())

    def test_variant_without_live_table_is_refused(self):
        text = config.DEFAULT_CONFIG.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.toml"
            p.write_text(text.replace('live_variant = "multi"', 'live_variant = "fvg_daily"'), encoding="utf-8")
            with self.assertRaises(ValueError):
                config.load(p, live=True)
            p.write_text(text.replace('live_variant = "multi"', 'live_variant = ""'), encoding="utf-8")
            self.assertEqual(config.load(p, live=True)["rules"], config.load()["rules"])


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


class TestBreakSetup(unittest.TestCase):
    # แท่ง M15 จริง 19:30-21:00 เวลาไทย 2026-12-22 จากรูปที่ผู้ใช้ส่ง
    PICTURE = [(3587.93, 3588.80, 3579.55, 3583.02), (3582.97, 3584.44, 3571.88, 3571.99), (3572.06, 3577.97, 3567.73, 3575.26),
               (3575.22, 3586.77, 3572.88, 3581.82), (3581.61, 3583.85, 3575.00, 3580.71), (3580.50, 3586.78, 3578.30, 3585.51),
               (3585.46, 3593.10, 3584.03, 3591.62)]

    def rig(self, d=0):
        return Rig(h4=-1, h1=-1, gate=Gate(FAIL_G4), enabled_setups=(7,), tp_rr=RR)

    def test_enters_at_the_bar_the_user_marked(self):
        r = self.rig().push(*self.PICTURE)
        self.assertEqual([(s.setup, s.dir, s.t, s.sl_ref) for s in r.signals], [(7, 1, T0 + 7 * M15, tk(3567.73))])

    def test_second_close_above_same_high_is_not_a_signal(self):
        r = self.rig().push(*self.PICTURE, (3591.6, 3592.0, 3586.0, 3586.5), (3586.5, 3592.9, 3586.2, 3592.5))
        self.assertEqual(len(r.signals), 1)

    def test_matches_direct_definition(self):
        rnd, p, q = random.Random(9), 200000, []
        for _ in range(4000):
            o = p + rnd.randint(-5, 5)
            p = o + rnd.randint(-150, 150)
            q.append((o, max(o, p) + rnd.randint(0, 60), min(o, p) - rnd.randint(0, 60), p))
        r = self.rig().push(*[tuple(x / 100 for x in b) for b in q])
        want = []
        for d in (1, -1):
            b = q if d > 0 else [(-o, -lo, -h, -c) for o, h, lo, c in q]
            for i in range(3, len(b)):
                hs = [j for j in range(max(1, i - 200), i) if b[j][1] > max(b[j - 1][1], b[j + 1][1]) and j + 1 <= i]
                ls = [j for j in range(max(1, i - 200), i) if b[j][2] < min(b[j - 1][2], b[j + 1][2]) and j + 1 <= i]
                if not hs or not ls or ls[-1] >= hs[-1]:
                    continue
                o, h, lo, c = b[i]
                if c > b[hs[-1]][1] and all(x[3] <= b[hs[-1]][1] for x in b[hs[-1]:i]) and c > o and (c - o) >= 0.5 * (h - lo):
                    want.append((T0 + (i + 1) * M15, d, min(x[2] for x in b[ls[-1]:i + 1])))
        self.assertGreater(len(want), 100)
        self.assertEqual(sorted((s.t, s.dir, s.sl_ref) for s in r.signals), sorted(want))


if __name__ == "__main__":
    unittest.main()
