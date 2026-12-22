import contextlib
import copy
import io
import random
import sys
import tempfile
import unittest
from pathlib import Path

from handbook_bot import config, runner
from handbook_bot.backtest import run
from handbook_bot.detectors import Bar
from handbook_bot.mt5_adapter import AccountChanged, MT5Client, MT5Error
from handbook_bot.risk import DAY

from .fake_mt5 import TF, FakeMT5

MULTI = config.load(variant="multi")["rules"]
START = 1_700_006_400 // DAY * DAY


def synth(days=60, seed=24, base=900):
    """ราคาสุ่มมีช่วงเทรนด์ แล้วรวมเป็น M15/H1/H4 จากแท่งฐานเดียวกัน"""
    rnd, p, drift, seq = random.Random(seed), 200000, 0, []
    scale = 1 if base == 900 else 0.6
    for k in range(days * DAY // base):
        if k % (DAY // base) == 0:
            drift = rnd.choice((-9, -5, 5, 9)) if rnd.random() < 0.5 else drift
        o = p + rnd.randint(-3, 3)
        c = o + round(rnd.gauss(drift * scale, 90 * scale))
        h, lo = max(o, c) + round(abs(rnd.gauss(0, 40 * scale))), min(o, c) - round(abs(rnd.gauss(0, 40 * scale)))
        seq.append(Bar(START + k * base, o, h, lo, c, rnd.choice((15, 20, 25))))
        p = c

    def agg(sec):
        out = {}
        for b in seq:
            t = b.t // sec * sec
            x = out.get(t)
            out[t] = Bar(t, b.o, b.h, b.l, b.c, b.spread) if x is None else Bar(t, x.o, max(x.h, b.h), min(x.l, b.l), b.c, x.spread)
        return list(out.values())

    bars = {n: agg(s) for n, s in TF.items() if s > base}
    return {**bars, {900: "M15", 300: "M5"}[base]: seq}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def cfg(self, mode="dry_run", **over):
        c = copy.deepcopy(config.load())
        c["run"].update(mode=mode, warmup_days=20)
        c["rules"]["min_rr"] = 0.5  # ให้มีออเดอร์พอสำหรับทดสอบเส้นทางของโค้ด
        c["filters"]["news_event_types"] = []
        c["files"]["news_csv"] = str(self.folder / "news.csv")
        c["rules"].update(over)
        return c

    def runner(self, cfg, fake):
        r = runner.Runner(cfg, MT5Client(cfg, fake, fake.clock), self.folder, clock=fake.clock)
        with contextlib.redirect_stdout(io.StringIO()):
            r.start()
        return r

    def play(self, r, fake, until, sec=900, demo=False):
        with contextlib.redirect_stdout(io.StringIO()):
            while fake.now + sec <= until:
                closing = fake.bars[fake.base][(int(fake.now) - START) // sec]
                fake.now += sec
                if demo:
                    fake.broker_exit(closing)
                r.poll()
        return r


class TestDryRun(Base):
    def scenario(self, seed=24, base=900, **over):
        bars = synth(seed=seed, base=base)
        fake = FakeMT5(bars, START + 25 * DAY + 1)
        fake.base = "M5" if base == 300 else "M15"
        return self.cfg(**over), fake

    def check_parity(self, base, cuts, **over):
        cfg, fake = self.scenario(seed=24 if base == 900 else 1, base=base, **over)
        live_from, end = int(fake.now) - 1, START + 50 * DAY
        r = self.runner(cfg, fake)
        start = r.state.d["start_t"]
        for cut in cuts:  # ปิดแล้วเปิดโปรแกรมใหม่ระหว่างทาง
            self.play(r, fake, START + cut * DAY + 1 + 7 * 900, base)
            r = self.runner(cfg, fake)
        self.play(r, fake, end + 1, base)
        # backtest: แท่งชุดเดียวกัน แต่ห้ามเปิดออเดอร์ก่อนเวลาที่เริ่มรันสด
        bt = {n: [b for b in s if b.t >= start - (120 * DAY if n in ("H4", "H1") else 0)] for n, s in fake.bars.items()}
        from handbook_bot import backtest
        orig = backtest.BacktestGate.quote
        backtest.BacktestGate.quote = lambda g, t: orig(g, t) if t >= live_from else None
        try:
            res = run(bt, r.spec, cfg, None, 10000.0, until=end)
        finally:
            backtest.BacktestGate.quote = orig
        want = [(f"{d['t']}|{d['setup']}|{d['plan']}", d["status"], d["codes"]) for d in res.decisions if d["t"] > live_from]
        got = [(k.rsplit("|", 1)[0], v["status"], v["codes"]) for k, v in sorted(r.state.d["signals"].items(), key=lambda x: int(x[0].split("|")[0]))]
        self.assertGreater(len(want), 5)
        self.assertEqual(got, want)
        self.assertGreater(len(res.trades), 2)
        self.assertAlmostEqual(r.paper_ledger.balance, 10000 + sum(t.net for t in res.trades), places=6)
        self.assertEqual(fake.sent, [])
        self.assertTrue(fake.checked)

    def test_live_equals_backtest_with_restarts(self):
        self.check_parity(900, (27, 33, 41))

    def test_live_equals_backtest_m5(self):
        self.check_parity(300, (30,), m5_mode=True)

    def test_live_equals_backtest_multi(self):
        self.check_parity(900, (30,), **MULTI)

    def test_dry_run_never_loads_order_module(self):
        sys.modules.pop("handbook_bot.mt5_orders", None)
        cfg, fake = self.scenario()
        r = self.runner(cfg, fake)
        self.play(r, fake, START + 30 * DAY)
        self.assertNotIn("handbook_bot.mt5_orders", sys.modules)
        self.assertIsNone(r.orders)
        pkg = Path(runner.__file__).parent
        self.assertEqual([p.name for p in pkg.glob("*.py") if ".order_send(" in p.read_text(encoding="utf-8")], ["mt5_orders.py"])

    def test_missed_signal_is_not_sent_late(self):
        cfg, fake = self.scenario()
        r = self.runner(cfg, fake)
        fake.now = START + 45 * DAY + 100  # ปิดเครื่องไป 20 วัน และตื่นช้ากว่า max_entry_delay
        with contextlib.redirect_stdout(io.StringIO()):
            r.poll()
        self.assertEqual((r.state.d["signals"], r.book.position), ({}, None))

    def test_local_clock_slightly_behind_server(self):
        """พบตอนรันจริง: เครื่องช้ากว่า Server 0.3 วินาที แท่งใหม่จึงมาก่อนเวลา T ของเครื่อง"""
        cfg, fake = self.scenario()
        fake.clock = lambda: fake.now - 1.4  # แท่ง T มาถึงตอนเครื่องแสดง T − 0.4
        r = self.runner(cfg, fake)
        self.play(r, fake, START + 45 * DAY)
        status = {v["status"] for v in r.state.d["signals"].values()}
        self.assertIn("OPENED", status)
        self.assertNotIn("OTHER", status)

    def blocked(self, act):
        for p in self.folder.glob("state_*"):
            p.unlink()
        cfg, fake = self.scenario()
        r = self.runner(cfg, fake)
        with contextlib.redirect_stdout(io.StringIO()):
            act(r, fake)
        self.play(r, fake, START + 45 * DAY)
        self.assertTrue(r.state.d["signals"])
        self.assertEqual({v["status"] for v in r.state.d["signals"].values()}, {"OTHER"})
        return r, " ".join(c for v in r.state.d["signals"].values() for c in v["codes"])

    def test_blockers(self):
        self.assertIn("STOP", self.blocked(lambda r, f: (self.folder / "STOP").touch())[1])
        (self.folder / "STOP").unlink()
        self.assertIn("Algo Trading", self.blocked(lambda r, f: setattr(f, "trade_allowed", False))[1])
        r, codes = self.blocked(lambda r, f: setattr(f, "tick_value", 2.0))
        self.assertIn("ค่าของสัญญา", codes)
        self.assertTrue(r.state.d["halt"])

    def test_wrong_server_time(self):
        self.assertIn("เวลา Server", self.blocked(lambda r, f: setattr(f, "server_shift", 7200.0))[1])

    def test_tick_value_mismatch(self):
        cfg, fake = self.scenario()
        client = MT5Client(cfg, fake, fake.clock)
        client.connect()
        spec = client.read_spec()
        from handbook_bot.risk import OrderPlan
        p = OrderPlan(1, 1, 200000, 199500, 201000, 0.1, 50.0, 2.0, 20, 0, "x", "a", "k")
        self.assertEqual(client.precheck(p, spec), [])
        p.risk_money = 60.0
        self.assertIn("เงินเสี่ยงไม่ตรง", client.precheck(p, spec)[0])

    def test_no_live_mode(self):
        text = config.DEFAULT_CONFIG.read_text(encoding="utf-8").replace(f'mode = "{config.load()["run"]["mode"]}"', 'mode = "live"')
        p = self.folder / "c.toml"
        p.write_text(text, encoding="utf-8")
        with self.assertRaises(ValueError):
            config.load(p)

    def test_log_masks_account(self):
        cfg, fake = self.scenario()
        self.runner(cfg, fake)
        text = "".join(p.read_text(encoding="utf-8") for p in self.folder.glob("*.json*"))
        self.assertNotIn("12345678", text)


class TestDemo(Base):
    """โค้ดส่งออเดอร์ทดสอบกับ MT5 ปลอมเท่านั้น"""

    def start(self, **kw):
        fake = FakeMT5(synth(), START + 25 * DAY + 1, allow_send=True, **kw)
        r = self.runner(self.cfg("demo"), fake)
        r.orders.sleep = lambda s: None
        return r, fake

    def first_order(self, mode="ok"):
        r, fake = self.start()
        fake.send_mode = mode
        with contextlib.redirect_stdout(io.StringIO()):
            while not fake.sent and fake.now < START + 55 * DAY:
                fake.now += 900
                r.poll()
        self.assertTrue(fake.sent)
        return r, fake

    def test_account_switch_pauses_and_resumes(self):
        r, fake = self.first_order()
        before, last_t, held = copy.deepcopy(r.state.d), r.last_t, fake.pos
        fake.login, fake.pos = 555, []  # บัญชีอื่น: ไม่มี position ของบอท
        for _ in range(3):
            fake.now += 900
            with self.assertRaises(AccountChanged):
                r.poll()
        with self.assertRaises(AccountChanged):
            r.c.connect()
        self.assertEqual((r.state.d, r.last_t, len(fake.sent)), (before, last_t, 1))
        fake.login, fake.pos = 12345678, held
        r.c.connect()
        with contextlib.redirect_stdout(io.StringIO()):
            r.poll()
        self.assertGreater(r.last_t, last_t)
        self.assertIsNone(r.state.d["halt"])
        self.assertIsNotNone(r.state.d["position"])

    def test_account_switch_during_signal_sends_nothing(self):
        """สลับบัญชีหลังตรวจต้นรอบแล้ว: ทั้งตอนอ่าน position และวินาทีสุดท้ายก่อนส่ง"""
        for where in ("positions_get", "order_check"):
            for p in self.folder.glob("state_*"):
                p.unlink()
            r, fake = self.start()
            orig, armed = getattr(fake, where), []

            def switch(*a, _orig=orig, _fake=fake, _r=r, _armed=armed, **k):
                if where == "order_check" or _r.in_bar:
                    _fake.login = 555
                    _armed.append(1)
                return _orig(*a, **k)

            step = r.feeder.step_m15
            r.in_bar = False

            def in_step(*a, _r=r, _step=step):
                _r.in_bar = True
                try:
                    _step(*a)
                finally:
                    _r.in_bar = False

            r.feeder.step_m15 = in_step
            setattr(fake, where, switch)
            with contextlib.redirect_stdout(io.StringIO()):
                while not armed and fake.now < START + 55 * DAY:
                    fake.now += 900
                    r.poll()
            self.assertTrue(armed, where)
            self.assertEqual(fake.sent, [], where)
            self.assertEqual([v["status"] for v in r.state.d["signals"].values()][-1], "OTHER")
            fake.login = 12345678  # กลับมาแล้วต้องเดินต่อได้ ไม่พังเพราะแท่งค้าง
            setattr(fake, where, orig)
            fake.now += 900
            with contextlib.redirect_stdout(io.StringIO()):
                r.poll()

    def test_start_on_other_account_refused(self):
        r, fake = self.start()
        saved = r.state.path.read_text(encoding="utf-8")
        self.assertNotIn("12345678", saved)
        fake.login = 555
        with self.assertRaises(AccountChanged):
            self.runner(self.cfg("demo"), fake)
        self.assertEqual(r.state.path.read_text(encoding="utf-8"), saved)

    def test_once_is_read_only(self):
        r, fake = self.first_order()  # หาเวลาที่มีสัญญาณ แล้วเริ่มใหม่ ณ เวลานั้นด้วยสถานะว่าง
        for p in self.folder.glob("state_*"):
            p.unlink()
        fake.sent.clear(), fake.pos.clear()
        cfg = self.cfg("demo")
        for ro, orders in ((True, 0), (False, 1)):
            r = runner.Runner(cfg, MT5Client(cfg, fake, fake.clock), self.folder, clock=fake.clock, read_only=ro)
            with contextlib.redirect_stdout(io.StringIO()):
                r.start()
            self.assertEqual(len(fake.sent), orders)
        fake.now += 2 * DAY  # เลยเวลาปิดบังคับแล้ว
        with contextlib.redirect_stdout(io.StringIO()):
            runner.Runner(cfg, MT5Client(cfg, fake, fake.clock), self.folder, clock=fake.clock, read_only=True).start()
        self.assertEqual((len(fake.sent), len(fake.pos)), (1, 1))

    def test_refuses_real_account(self):
        with self.assertRaises(MT5Error):
            self.start(trade_mode=2)

    def test_order_has_sl_tp_magic_and_journal(self):
        r, fake = self.start()
        self.play(r, fake, START + 50 * DAY, demo=True)
        opens = [q for q in fake.sent if "position" not in q]
        self.assertGreater(len(opens), 2)
        for q in opens:
            self.assertTrue(q["sl"] > 0 and q["tp"] > 0 and q["magic"] == 20261212 and len(q["comment"]) <= 29)
        self.assertFalse([q for q in fake.sent if q["action"] == 6])  # ไม่เคยแก้ SL/TP
        self.assertIsNone(r.state.d["halt"])
        rows = (self.folder / "journal.csv").read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(len(rows) - 1, len(opens) - len(fake.pos))

    def test_multi_sends_labelled_orders_from_several_setups(self):
        cfg, live = self.cfg("demo", **MULTI), config.load(live=True)
        cfg["run"].update(magic=live["run"]["magic"], comment_prefix=live["run"]["comment_prefix"])
        cfg["risk"] = live["risk"]
        fake = FakeMT5(synth(), START + 25 * DAY + 1, allow_send=True)
        r = self.runner(cfg, fake)
        r.orders.sleep = lambda s: None
        self.play(r, fake, START + 50 * DAY, demo=True)
        opens = [q for q in fake.sent if "position" not in q]
        self.assertGreater(len({q["comment"] for q in opens}), 1)
        self.assertIn("HBM:S7", {q["comment"] for q in opens})
        for q in opens:
            self.assertEqual(q["magic"], live["run"]["magic"])
            self.assertGreaterEqual(abs(q["tp"] - q["price"]), 1.5 * abs(q["price"] - q["sl"]) - 0.02)
            self.assertLessEqual(abs(q["price"] - q["sl"]) * 100 * q["volume"], 10500 * 0.0025)
        self.assertIsNone(r.state.d["halt"])

    def test_timeout_but_filled_is_not_resent(self):
        r, fake = self.first_order("timeout_filled")
        self.assertEqual((len(fake.sent), len(fake.pos)), (1, 1))
        self.assertIsNotNone(r.state.d["position"])

    def test_reject_is_not_retried(self):
        r, fake = self.first_order("reject")
        self.assertEqual((len(fake.sent), fake.pos), (1, []))
        self.assertTrue(r.state.d["halt"])

    def test_position_without_sl_is_closed(self):
        r, fake = self.first_order("no_sl")
        self.assertEqual(fake.pos, [])
        self.assertTrue(r.state.d["halt"])

    def test_external_edit_and_unknown_position(self):
        r, fake = self.first_order()
        fake.pos[0].sl -= 5
        with contextlib.redirect_stdout(io.StringIO()):
            r.sync_position()
        self.assertIn("แก้จากภายนอก", r.state.d["halt"])
        r.state.d.update(halt=None, position=None)
        with contextlib.redirect_stdout(io.StringIO()):
            r.sync_position()
        self.assertIn("ไม่มีแผน", r.state.d["halt"])

    def test_restart_keeps_plan_and_ledger_ignores_other_bot(self):
        r, fake = self.first_order()
        r2 = self.runner(self.cfg("demo"), fake)
        self.assertEqual(r2.state.d["position"], r.state.d["position"])
        self.assertIsNone(r2.state.d["halt"])
        led = r2.orders.ledger(int(fake.now))
        self.assertEqual(led.opened, 1)
        from types import SimpleNamespace as NS
        fake.deals += [NS(position_id=9, entry=e, price=1, profit=-300.0 * e, commission=0, swap=0, fee=0, time=int(fake.now), reason=4, magic=20260101,
                          symbol="XAUUSDm") for e in (0, 1)]
        fake.balance -= 300
        led = r2.orders.ledger(int(fake.now))
        self.assertEqual((led.day_loss, led.streak, led.day_start_balance), (0, 0, 10000.0))


if __name__ == "__main__":
    unittest.main()
