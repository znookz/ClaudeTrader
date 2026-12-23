import csv
import math
import tempfile
import tomllib
import unittest
from pathlib import Path

from lab_bot.__main__ import CONFIG, Feeder
from lab_bot.book import PaperBook, entry_block, limit_hit, stop_and_target
from lab_bot.engine import LONG, SHORT, Bar, Engine, Signal

CFG = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
T0 = 20_000 * 86400 + 10 * 3600  # 10:00 UTC


def sig(t, side, stop):
    return Signal(t, side, "bounce", "swing", stop, stop, stop, "swing", "with")


def wave(n):
    out, prev = [], 3000.0
    for i in range(n):
        c = 3000 + 12 * math.sin(i / 97) + 4 * math.sin(i / 11) + 1.5 * math.sin(i / 3)
        out.append(Bar(T0 + i * 60, prev, max(prev, c) + 0.4, min(prev, c) - 0.4, c, 0.2))
        prev = c
    return out


def merge(m1, size):
    groups = {}
    for b in m1:
        groups.setdefault(b.t // size * size, []).append(b)
    return [Bar(t, g[0].open, max(b.high for b in g), min(b.low for b in g), g[-1].close) for t, g in groups.items()]


class RiskTest(unittest.TestCase):
    def test_daily_limit_counts_open_risk(self):
        r = CFG["risk"]
        self.assertEqual(entry_block(r, T0, 0.2, 1000, -90, [], 9, 0), "")
        self.assertEqual(entry_block(r, T0, 0.2, 1000, -90, [5], 9, 0), "daily_loss_limit")
        self.assertTrue(limit_hit(r, 1000, -100))
        self.assertFalse(limit_hit(r, 1000, -99))

    def test_other_blocks(self):
        r = CFG["risk"]
        self.assertEqual(entry_block(r, T0 + 11 * 3600, 0.2, 1000, 0, [], 3, 0), "session")
        self.assertEqual(entry_block(r, T0, 0.9, 1000, 0, [], 3, 0), "spread")
        self.assertEqual(entry_block(r, T0, 0.2, 1000, 0, [3, 3, 3], 3, 0), "max_positions")
        self.assertEqual(entry_block(r, T0, 0.2, 1000, 0, [], 3, T0 - 60), "cooldown")

    def test_stop_and_target(self):
        o = CFG["orders"]
        sl, tp = stop_and_target(LONG, 3000, 2999.5, o)
        self.assertEqual((sl, tp), (2998.5, 3002.25))
        self.assertIsNone(stop_and_target(LONG, 3000, 2900, o))
        self.assertIsNone(stop_and_target(SHORT, 3000, 2999, o))


class PaperTest(unittest.TestCase):
    def run_book(self, side, bars, stop, balance=1000.0):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "t.csv"
            book = PaperBook(CFG, balance, 100, out)
            book.pending = sig(bars[0].t, side, stop)
            for b in bars:
                book.on_bar(b)
            rows = list(csv.DictReader(out.read_text(encoding="utf-8").splitlines())) if out.exists() else []
        return book, rows

    def test_long_pays_spread_and_stop_wins_tie(self):
        book, rows = self.run_book(LONG, [Bar(T0, 3000, 3010, 2990, 3000, 0.2)], 2998.0)
        self.assertEqual(rows[0]["reason"], "sl")
        self.assertAlmostEqual(float(rows[0]["entry"]), 3000.3)
        self.assertAlmostEqual(float(rows[0]["exit"]), 2997.9)

    def test_short_stop_triggers_on_ask(self):
        _, rows = self.run_book(SHORT, [Bar(T0, 3000, 3001.9, 2999, 3000, 0.2)], 3002.0)
        self.assertEqual(rows[0]["reason"], "sl")

    def test_daily_limit_closes_and_stops(self):
        bars = [Bar(T0, 3000, 3000.5, 2999.5, 3000, 0.2), Bar(T0 + 60, 3000, 3000, 2996.5, 2996.6, 0.2)]
        book, rows = self.run_book(LONG, bars, 2995.0, balance=53.0)
        self.assertEqual(book.open, [])
        self.assertEqual(rows, [])  # เสี่ยง 5.3 > 10% ของ 53 → ไม่เข้าเลย
        self.assertEqual(book.blocked, {"daily_loss_limit": 1})


class EngineTest(unittest.TestCase):
    def signals(self, m1, limit=None):
        cut = m1[:limit]
        return [s for _, s in Feeder(Engine(CFG)).feed(cut, merge(cut, 900), merge(cut, 3600)) if s]

    def test_signals_exist_and_do_not_change_with_future_bars(self):
        m1 = wave(6001)
        full = self.signals(m1)
        part = self.signals(m1, 4007)
        self.assertGreater(len(part), 0)
        self.assertEqual(part, full[:len(part)])
        for s in full:
            self.assertIn(s.side, (LONG, SHORT))


if __name__ == "__main__":
    unittest.main()
