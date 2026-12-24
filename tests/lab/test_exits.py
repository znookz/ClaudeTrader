import unittest

from backtests.lab_exits.run import pivots, resolve
from lab_bot.engine import Bar

T0 = 1_790_000_000 // 86400 * 86400 + 3600  # 01:00 UTC


def bars(rows):
    return [Bar(T0 + 60 * i, o, h, l, c, 0.0) for i, (o, h, l, c) in enumerate(rows)]


def run(data, rule, window=1, **trade):
    t = {"side": 1, "entry": 100.0, "sl": 98.0, "tp": 103.0, "zone_lo": 99.0, "zone_hi": 99.5, **trade}
    lows, highs = pivots(data, window)
    return resolve(data, 0, t, rule, lows, highs, 0.0, 20 * 60 + 45, 1.0)


class ExitRules(unittest.TestCase):
    def test_hold_reaches_stop(self):
        data = bars([(100, 100.5, 99.5, 100), (100, 100, 97, 97.5)])
        self.assertEqual(run(data, "hold"), (98.0, "sl", 1))

    def test_zone_close_exits_at_next_open(self):
        data = bars([(100, 100.5, 98.5, 98.8), (98.7, 99, 98.5, 98.9)])
        self.assertEqual(run(data, "B"), (98.7, "rule", 1))

    def test_structure_uses_only_a_confirmed_swing_formed_while_holding(self):
        data = bars([(100, 101, 99.6, 100.5), (100.5, 101, 99.2, 100), (100, 101, 99.8, 100.4),
                     (100.4, 100.5, 98.9, 99.0), (99.1, 99.5, 98.5, 99)])
        self.assertEqual(run(data, "A"), (99.1, "rule", 4))

    def test_break_even_applies_from_the_next_bar(self):
        data = bars([(100, 102.2, 99.9, 102), (102, 102, 99, 99.5)])
        self.assertEqual(run(data, "C"), (100.0, "be", 1))
        self.assertIsNone(run(data, "hold"))

    def test_nearer_target_takes_profit_at_1r(self):
        data = bars([(100, 102.1, 99.9, 102)])
        self.assertEqual(run(data, "D"), (102.0, "tp", 0))

    def test_trailing_locks_entry_after_1r(self):
        data = bars([(100, 102.2, 100.1, 102), (102, 102, 99, 99.5)])
        self.assertEqual(run(data, "E"), (100.0, "be", 1))

    def test_profit_lock_ignores_a_break_without_profit(self):
        data = bars([(100, 101, 99.6, 100.5), (100.5, 101, 99.2, 100), (100, 101, 99.8, 100.4),
                     (100.4, 100.5, 98.9, 99.0), (99.1, 99.5, 98.5, 99)])
        self.assertIsNone(run(data, "F"))

    def test_short_mirrors_long(self):
        data = bars([(100, 101.5, 99.5, 101.2), (101.3, 101.5, 101, 101.2)])
        got = run(data, "B", side=-1, sl=102.0, tp=97.0, zone_lo=100.5, zone_hi=101.0)
        self.assertEqual(got, (101.3, "rule", 1))


if __name__ == "__main__":
    unittest.main()
