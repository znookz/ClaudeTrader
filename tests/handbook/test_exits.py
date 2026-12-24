import unittest

from backtests.handbook_exits.run import ExitBook
from handbook_bot.detectors import Bar
from handbook_bot.risk import ContractSpec, OrderPlan

SPEC = ContractSpec(tick_size=0.001, tick_value=0.1, volume_min=0.01, volume_max=200.0, volume_step=0.01,
                    stops_level=0.0, digits=3, swap_long=0.0, swap_short=0.0, triple_weekday=2)
P = {"swing_n": 1, "be_trigger_r": 1.0, "tp_r": 1.0, "lock_min_r": 0.5, "arm_frac": 0.5, "keep_frac": 0.25}


class NoDeadline:
    def close_deadline(self, t):
        return None


def run(rule, rows, d=1):
    book = ExitBook(SPEC, NoDeadline(), 0, 0.0, 21, rule=rule, p=P)
    plan = OrderPlan(7, d, 1000, 1000 - d * 100, 1000 + d * 200, 0.01, 1.0, 2.0, 0, 0, "x", "break", "k")
    book.open(plan, 0)
    for i, (o, h, l, c) in enumerate(rows):
        done = book.on_bar(Bar(900 * i, o, h, l, c, 0), 900)
        if done:
            return done.exit, done.reason
    return None


class ExitRules(unittest.TestCase):
    def test_g_keeps_a_quarter_of_the_target_after_half_way(self):
        rows = [(1000, 1110, 990, 1100), (1100, 1100, 1020, 1030)]
        self.assertEqual(run("G", rows), (1050, "SL"))
        self.assertIsNone(run("hold", rows))

    def test_g_short(self):
        rows = [(1000, 1010, 890, 900), (900, 980, 900, 970)]
        self.assertEqual(run("G", rows, d=-1), (950, "SL"))

    def test_d_takes_one_r(self):
        self.assertEqual(run("D", [(1000, 1100, 990, 1090)]), (1100, "TP"))


if __name__ == "__main__":
    unittest.main()
