"""สมุดบันทึกไม้มือ: คิดความเสี่ยง/R ถูก เตือนถูก และไม่มีทางส่งออเดอร์"""
import csv
import json
import tempfile
import tkinter as tk
import tomllib
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from tools.manual_journal import __main__ as app
from tools.manual_journal.alerts import AlertTracker, find_alerts
from tools.manual_journal.note_window import NoteWindow
from tools.manual_journal.notes import NoteBook, Prompter
from tools.manual_journal.reader import live_positions, read_trades

NOW = datetime(2026, 12, 25, tzinfo=timezone.utc)
T0 = int(datetime(2026, 12, 22, 15, tzinfo=timezone.utc).timestamp())
LIMITS = {"risk_per_trade_pct": 1.0, "max_total_risk_pct": 1.5}
BOT = 20261223


class FakeMT5:
    """มีเฉพาะฟังก์ชันอ่าน: ถ้าโค้ดเรียก order_send / order_check จะล้มด้วย AttributeError"""
    POSITION_TYPE_BUY = ORDER_TYPE_BUY = DEAL_TYPE_BUY = 0
    ORDER_TYPE_SELL = DEAL_TYPE_SELL = 1
    DEAL_ENTRY_IN, DEAL_ENTRY_OUT, DEAL_ENTRY_INOUT = 0, 1, 2
    DEAL_REASON_CLIENT, DEAL_REASON_MOBILE, DEAL_REASON_WEB, DEAL_REASON_SL, DEAL_REASON_TP, DEAL_REASON_SO = 0, 1, 2, 4, 5, 6

    def __init__(self, balance=10000.0):
        self.info = NS(server="S", login=1, balance=balance)
        self.positions, self.deals, self.orders = [], [], []

    def account_info(self):
        return self.info

    def positions_get(self):
        return tuple(self.positions)

    def history_deals_get(self, a, b):
        return tuple(self.deals)

    def history_orders_get(self, a, b):
        return tuple(self.orders)

    def order_calc_profit(self, kind, symbol, lots, start, end):
        return (end - start) * (1 if kind == 0 else -1) * lots * 100

    def last_error(self):
        return (-1, "x")

    def deal(self, pid, t, entry, kind, lots, price, profit=0.0, magic=0, reason=0, commission=0.0, symbol="XAUUSDm"):
        n = len(self.deals) + 1
        self.deals.append(NS(ticket=n, order=1000 + n, time=T0 + t, time_msc=(T0 + t) * 1000, position_id=pid, entry=entry, type=kind, volume=lots,
                             price=price, profit=profit, commission=commission, swap=0.0, fee=0.0, magic=magic, reason=reason, symbol=symbol))
        return 1000 + n

    def open(self, pid, t, kind, lots, price, sl, **kw):
        self.orders.append(NS(ticket=self.deal(pid, t, 0, kind, lots, price, **kw), sl=sl))

    def live(self, pid, kind, lots, price, sl, magic=0):
        self.positions.append(NS(identifier=pid, magic=magic, type=kind, symbol="XAUUSDm", volume=lots, price_open=price, sl=sl))


def read(mt5, first_sl=None):
    return read_trades(mt5, 0, first_sl or {}, "UTC", NOW)


class ReaderTest(unittest.TestCase):
    def two_sells(self):
        """สองไม้จริงของวันที่ 22 ธ.ค.: 1 lot ทั้งคู่ เปิดซ้อนกัน"""
        m = FakeMT5(balance=12161.50)
        m.open(1, 0, 1, 1.0, 3604.756, 3621.864)
        m.open(2, 1800, 1, 1.0, 3611.939, 3621.864)
        m.deal(1, 5000, 1, 0, 1.0, 3597.540, profit=721.60)
        m.deal(2, 5001, 1, 0, 1.0, 3597.540, profit=1439.90)
        return m

    def test_risk_r_and_overlap(self):
        a, b = read(self.two_sells())
        self.assertEqual((a.side, a.status, a.exit_reason, a.sl_source), ("SELL", "closed", "manual", "order"))
        self.assertAlmostEqual(a.balance_at_entry, 10000.0)
        self.assertAlmostEqual(a.risk_usd, 1710.80)
        self.assertAlmostEqual(a.risk_pct, 17.108)
        self.assertAlmostEqual(a.total_risk_pct, 17.108)
        self.assertAlmostEqual(b.total_risk_pct, 27.033)
        self.assertAlmostEqual(a.r, 0.422)
        self.assertAlmostEqual(b.r, 1.451)
        self.assertEqual(a.open_utc, "2026-12-22 15:00:00")

    def test_bot_trades_excluded_but_counted_in_balance(self):
        m = FakeMT5(balance=9900.0)
        m.open(1, 0, 0, 0.01, 3600.0, 3590.0)
        m.open(2, 10, 0, 0.01, 3600.0, 3590.0, magic=BOT)
        m.deal(2, 20, 1, 1, 0.01, 3500.0, profit=-100.0)  # ปิดไม้บอทด้วยมือ (magic 0) ยังเป็นไม้ของบอท
        m.live(2, 0, 0.01, 3600.0, 3590.0, magic=BOT)
        trades = read(m)
        self.assertEqual([t.position_id for t in trades], [1])
        self.assertAlmostEqual(trades[0].balance_at_entry, 10000.0)
        self.assertEqual(live_positions(m, 0), [])

    def test_partial_close_stays_open_then_sums_all_costs(self):
        m = FakeMT5()
        m.open(1, 0, 0, 0.02, 3600.0, 3590.0, commission=-1.0)
        m.deal(1, 10, 1, 1, 0.01, 3610.0, profit=10.0)
        self.assertEqual((read(m)[0].status, read(m)[0].r), ("open", None))
        m.deal(1, 20, 1, 1, 0.01, 3590.0, profit=-10.0, reason=4)
        t = read(m)[0]
        self.assertEqual((t.status, t.exit_reason, t.net_usd), ("closed", "sl", -1.0))
        self.assertAlmostEqual(t.r, -0.05)
        self.assertAlmostEqual(t.exit, 3600.0)

    def test_missing_sl_uses_first_seen_or_stays_unknown(self):
        m = FakeMT5()
        m.open(1, 0, 0, 0.01, 3600.0, 0.0)
        m.deal(1, 10, 1, 1, 0.01, 3610.0, profit=10.0)
        t = read(m)[0]
        self.assertEqual((t.initial_sl, t.risk_pct, t.r, t.sl_source), (None, None, None, ""))
        t = read(m, {"1": 3595.0})[0]
        self.assertEqual((t.sl_source, t.r), ("watch", 2.0))


class AlertTest(unittest.TestCase):
    def alerts(self, *positions):
        m = FakeMT5()
        for i, (kind, lots, price, sl) in enumerate(positions, 1):
            m.live(i, kind, lots, price, sl)
        return find_alerts(live_positions(m, 0), LIMITS)

    def test_limits(self):
        self.assertEqual(self.alerts((0, 0.1, 3600, 3590)), {})  # 1.0% พอดี = ไม่เกิน
        self.assertEqual(set(self.alerts((0, 0.11, 3600, 3590))), {("trade", 1)})
        self.assertEqual(set(self.alerts((0, 0.09, 3600, 3590), (1, 0.09, 3600, 3610))), {("total",)})
        self.assertEqual(set(self.alerts((0, 0.01, 3600, 0.0))), {("no_sl", 1)})
        self.assertEqual(self.alerts((0, 1.0, 3600, 3601)), {})  # SL ล็อกกำไรแล้ว

    def test_tracker_does_not_nag(self):
        t = AlertTracker(60, 1.1)
        self.assertEqual(t.update({("trade", 1): (2.0, "a")}, 0), ["a"])
        self.assertEqual(t.update({("trade", 1): (2.1, "a")}, 5), [])
        self.assertEqual(t.update({("trade", 1): (3.0, "b")}, 10), ["b"])
        self.assertEqual(t.update({}, 15), [])
        self.assertEqual(t.update({("trade", 1): (2.0, "a")}, 20), ["a"])

    def test_no_sl_grace(self):
        t, alert = AlertTracker(60, 1.1), {("no_sl", 1): (0.0, "x")}
        self.assertEqual([t.update(alert, s) for s in (0, 59, 60, 65)], [[], [], ["x"], []])


class JournalCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.mt5 = FakeMT5()
        self.cfg = tomllib.loads(app.CONFIG.read_text(encoding="utf-8"))

    def journal(self):
        return app.Journal(self.mt5, self.cfg, LIMITS, "UTC", "UTC", self.dir)

    def rows(self):
        with open(self.dir / "trades.csv", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))


class JournalTest(JournalCase):
    def test_sl_set_later_survives_restart_and_history_lag(self):
        m, j = self.mt5, self.journal()
        m.open(1, 0, 0, 0.01, 3600.0, 0.0)
        m.live(1, 0, 0.01, 3600.0, 0.0)
        j.record(j.check(0)[0], 0)
        m.positions[0].sl = 3595.0
        j.check(5)
        m.positions[0].sl = 3602.0  # เลื่อน SL ภายหลัง: R ยังใช้ SL แรก
        j = self.journal()  # เปิดโปรแกรมใหม่
        j.record(j.check(0)[0], 0)
        m.positions.clear()
        self.assertEqual(j.record(j.check(5)[0], 5), [])  # ไม้หายแล้วแต่ประวัติยังไม่มา
        m.deal(1, 10, 1, 1, 0.01, 3610.0, profit=10.0, reason=5)
        closed = j.record(j.check(10)[0], 10)
        self.assertEqual([(x["r"], x["exit_reason"]) for x in closed], [("2.0", "tp")])
        self.assertEqual(j.record(j.check(15)[0], 15), [])

    def test_old_account_rows_are_kept(self):
        self.mt5.open(1, 0, 0, 0.01, 3600.0, 3590.0)
        j = self.journal()
        j.refresh(j.positions())
        self.mt5.info, self.mt5.deals, self.mt5.orders = NS(server="S", login=2, balance=500.0), [], []
        text, _ = j.refresh(j.positions())
        self.assertEqual(len(self.rows()), 1)
        self.assertIn("ยังไม่มีไม้", text)
        self.assertNotIn(",1,S", (self.dir / "trades.csv").read_text(encoding="utf-8-sig"))

    def test_alert_is_delivered_when_csv_is_locked(self):
        self.mt5.live(1, 0, 1.0, 3600.0, 3590.0)
        self.cfg["notes"]["ask"] = False  # ไม่เปิดหน้าต่างจริงระหว่างเทสต์
        j = self.journal()
        shown = []
        with patch.object(app, "merge_csv", side_effect=PermissionError("locked")), patch.object(app, "popup", shown.append), \
                patch.object(app.time, "sleep", side_effect=KeyboardInterrupt), patch("builtins.print"):
            with self.assertRaises(KeyboardInterrupt):
                app.watch(j, self.mt5)
        self.assertEqual(len(shown), 1)
        self.assertIn("10.00%", shown[0])

    def test_summary_flags_over_limit(self):
        self.mt5.info.balance = 9000.0
        self.mt5.open(1, 0, 0, 1.0, 3600.0, 3590.0)
        self.mt5.deal(1, 10, 1, 1, 1.0, 3590.0, profit=-1000.0, reason=4)
        j = self.journal()
        text, _ = j.refresh(j.positions())
        for part in ("10.00 ⚠", "-1.00R", "1/1 ไม้", "โดน SL", "ยังสรุปฝีมือไม่ได้"):
            self.assertIn(part, text)

    def symbol_section(self, *trades):
        """trades = (ตลาด, SL, ผล USD หรือ None ถ้ายังเปิดอยู่) · เข้าที่ 3600 ขนาด 0.01 lot"""
        for pid, (symbol, sl, profit) in enumerate(trades, 1):
            self.mt5.open(pid, pid * 100, 0, 0.01, 3600.0, sl, symbol=symbol)
            if profit is not None:
                self.mt5.deal(pid, pid * 100 + 50, 1, 1, 0.01, 3600.0 + profit, profit=profit, symbol=symbol)
        j = self.journal()
        text, _ = j.refresh(j.positions())
        return text.partition("## ผลแยกตามตลาด")[2].partition("\n## ")[0]

    def test_symbol_table_adds_up_each_market(self):
        text = self.symbol_section(("EURUSDm", 3590.0, 5.0), ("XAUUSDm", 3590.0, 20.0), ("XAUUSDm", 3590.0, -10.0), ("XAUUSDm", 0.0, -4.0), ("EURUSDm", 3590.0, None))
        rows = [line for line in text.splitlines() if "USDm" in line]
        self.assertEqual(rows, [  # ไม้มากอยู่บน · ไม้ที่ไม่รู้ SL นับใน USD แต่ไม่นับใน R · ไม้ที่ยังเปิดอยู่ไม่นับ
            "| XAUUSDm | 3 | 33% | +6.00 | +0.50 ± 1.50 | 2 | น้อยเกินไป |",
            "| EURUSDm | 1 | 100% | +5.00 | +0.50 | 1 | น้อยเกินไป |"])
        self.assertIn("เทียบกันตรง ๆ ไม่ได้", text)

    def test_symbol_table_without_known_risk_or_other_markets(self):
        text = self.symbol_section(("XAUUSDm", 0.0, 7.0))
        self.assertIn("| XAUUSDm | 1 | 100% | +7.00 | - | 0 | น้อยเกินไป |", text)
        self.assertNotIn("เทียบกันตรง ๆ ไม่ได้", text)

    def test_symbol_mark_goes_away_with_enough_trades(self):
        self.cfg["summary"]["min_trades_per_setup"] = 2
        self.assertIn("| 2 |  |", self.symbol_section(("XAUUSDm", 3590.0, 7.0), ("XAUUSDm", 3590.0, 3.0)))

    def test_no_symbol_table_before_the_first_close(self):
        self.assertEqual(self.symbol_section(("XAUUSDm", 3590.0, None)), "")

    def test_limits_come_from_risk_toml(self):
        _, limits = app.load_config()
        self.assertEqual(limits["risk_per_trade_pct"], app.load_risk_config()["limits"]["risk_per_trade_pct"])

    def test_source_never_names_order_functions(self):
        for f in Path(app.__file__).parent.glob("*.py"):
            for word in ("order_send", "order_check", "TRADE_ACTION"):
                self.assertNotIn(word, f.read_text(encoding="utf-8"), f.name)


class FakeWindow:
    """แทน process ของหน้าต่าง"""

    def __init__(self, title, cfg):
        self.title, self.returncode, self.out, self.terminated = title, None, "", False

    def answer(self, value, code=0):
        self.out, self.returncode = json.dumps(value), code

    def poll(self):
        return self.returncode

    def communicate(self):
        return self.out, "Traceback\nTclError: boom"

    def terminate(self):
        self.terminated = True


class NotesTest(JournalCase):
    def setUp(self):
        super().setUp()
        self.windows = []

        def opener(title, cfg):
            self.windows.append(FakeWindow(title, cfg))
            return self.windows[-1]

        self.prompter = Prompter(self.cfg["notes"], opener)

    def step(self, j, now):
        live, _ = j.check(now)
        app.ask_reasons(j, self.prompter, live)
        return j.record(live, now)

    def open_trade(self, pid, t=0):
        self.mt5.open(pid, t, 0, 0.01, 3600.0, 3590.0)
        self.mt5.live(pid, 0, 0.01, 3600.0, 3590.0)

    def close_trade(self, pid, profit, t=50):
        self.mt5.positions = [p for p in self.mt5.positions if p.identifier != pid]
        self.mt5.deal(pid, t, 1, 1, 0.01, 3600.0 + profit, profit=profit)

    def test_asks_once_per_trade_one_window_at_a_time(self):
        j = self.journal()
        self.open_trade(1)
        self.open_trade(2, 5)
        self.step(j, 0)
        self.step(j, 5)
        self.assertEqual([w.title for w in self.windows], ["BUY 0.01 XAUUSDm ที่ 3600"])
        self.windows[0].answer({"setup": "เบรก", "note": " หลุด \n กรอบ | H1 "})
        self.step(j, 10)
        self.assertEqual(len(self.windows), 2)
        self.windows[1].answer(None)  # ข้าม
        for t in (15, 20, 25):
            self.step(j, t)
        self.assertEqual(len(self.windows), 2)
        self.assertEqual([(x["setup"], x["note"], x["note_timing"]) for x in self.rows()], [("เบรก", "หลุด กรอบ | H1", "ก่อนปิดไม้"), ("", "", "")])
        self.assertIn("หลุด กรอบ \\| H1", (self.dir / "summary.md").read_text(encoding="utf-8"))
        self.prompter = Prompter(self.cfg["notes"], lambda *a: self.fail("ข้ามแล้วไม่ถามซ้ำหลังเปิดโปรแกรมใหม่"))
        self.step(self.journal(), 0)

    def test_setup_table_ignores_reasons_written_after_close(self):
        j = self.journal()
        for pid, profit in ((1, 20.0), (2, -10.0), (3, 30.0)):
            self.open_trade(pid, pid)
            self.step(j, pid * 100)
            if pid < 3:
                self.windows[-1].answer({"setup": "เบรก", "note": ""})
                self.step(j, pid * 100 + 5)
            self.close_trade(pid, profit)
            self.step(j, pid * 100 + 10)
        self.windows[-1].answer({"setup": "ข่าว", "note": ""})  # ตอบหลังไม้ปิดแล้ว
        self.step(j, 400)
        text = (self.dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("| เบรก | 2 | 50% | +10.00 | +0.50 ± 1.50 | 2 | น้อยเกินไป |", text)
        self.assertNotIn("| ข่าว | 1 |", text)
        self.assertIn("ไม่นับ 1 ไม้", text)

    def test_broken_window_does_not_stop_alerts_or_recording(self):
        j = self.journal()
        self.open_trade(1)
        self.step(j, 0)
        self.windows[0].answer(None, code=1)
        with patch("builtins.print") as shown:
            self.step(j, 5)
        self.assertIn("boom", shown.call_args[0][0])
        self.assertEqual(len(self.rows()), 1)
        self.step(j, 10)
        self.assertEqual(len(self.windows), 1)

    def test_notes_from_another_process_are_not_overwritten(self):
        j = self.journal()
        self.open_trade(1)
        self.open_trade(2, 5)
        self.step(j, 0)
        self.windows[0].answer(None)
        self.step(j, 5)
        other = NoteBook(self.dir / "notes.json")  # --notes ในอีกหน้าต่าง
        other.add(j.account, 1, {"setup": "กลับตัว", "note": "x"}, True)
        other.flush()
        self.windows[1].answer({"setup": "เบรก", "note": ""})
        self.step(j, 10)
        self.assertEqual([x["setup"] for x in self.rows()], ["กลับตัว", "เบรก"])

    def test_answer_survives_failed_write(self):
        book = NoteBook(self.dir / "notes.json")
        book.add("a", 1, {"setup": "เบรก", "note": ""}, True)
        with patch("tools.manual_journal.notes.write_text", side_effect=PermissionError), self.assertRaises(PermissionError):
            book.flush()
        self.assertTrue(book.dirty)
        book.flush()
        self.assertEqual(NoteBook(self.dir / "notes.json").get("a", 1)["setup"], "เบรก")

    def test_csv_from_before_notes_is_readable(self):
        self.open_trade(1)
        j = self.journal()
        j.refresh(j.positions())
        path = self.dir / "trades.csv"
        rows = self.rows()
        old = [c for c in rows[0] if c not in ("setup", "note", "note_timing")]
        path.write_text(",".join(old) + "\n" + ",".join(rows[0][c] for c in old) + "\n", encoding="utf-8-sig")
        self.mt5.info = NS(server="S", login=2, balance=1.0)
        self.mt5.deals, self.mt5.orders, self.mt5.positions = [], [], []
        self.open_trade(9)
        j.refresh(j.positions())
        self.assertEqual([(x["position_id"], x["setup"]) for x in self.rows()], [("1", ""), ("9", "")])

    def test_window_is_closed_when_program_stops(self):
        self.open_trade(1)
        self.step(self.journal(), 0)
        self.prompter.close()
        self.assertTrue(self.windows[0].terminated)


class WindowTest(unittest.TestCase):
    def window(self):
        root = tk.Tk()
        root.withdraw()
        return NoteWindow(root, {"title": "t", "setups": ["ก", "ข"], "max_length": 5})

    def test_save_needs_a_setup_and_limits_length(self):
        w = self.window()
        w.save()
        self.assertEqual((w.answer, str(w.save_button["state"])), (None, "disabled"))
        w.root.children["!frame"].winfo_children()[2].invoke()  # ท่าที่สอง
        w.entry.insert(0, "123456789")
        w.entry.insert(0, "abc")
        self.assertEqual(str(w.save_button["state"]), "normal")
        w.save()
        self.assertEqual(w.answer, {"setup": "ข", "note": "abc"})

    def test_skip(self):
        w = self.window()
        w.root.destroy()
        self.assertIsNone(w.answer)


if __name__ == "__main__":
    unittest.main()
