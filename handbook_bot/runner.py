"""รันสดกับ MT5:  python -m handbook_bot.runner [--once] [--clear-halt]

โหมดมาจาก config [run].mode
- dry_run: ทำทุกอย่างรวม order_check แต่ไม่โหลดโมดูลส่งออเดอร์ ผลของออเดอร์จำลองด้วยแท่งจริง
- demo:    ส่งออเดอร์บนบัญชี Demo เท่านั้น
การเริ่มใหม่: ป้อนแท่งซ้ำตั้งแต่จุดเริ่มเดิม แล้วใช้ผลของสัญญาณที่บันทึกไว้ จึงได้โซน/ระดับที่ใช้แล้วชุดเดิม
สัญญาณที่ผ่านไประหว่างโปรแกรมปิดอยู่ = ไม่เข้า และโซน/ระดับถือว่าใช้แล้ว"""
import argparse
import json
import msvcrt
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

from tools.execution.early_close import entries_blocked, must_be_flat

from .config import ROOT, load, rules_from, to_ticks
from .data import TIMEFRAMES, to_bars
from .engine import FAIL_OTHER, OPENED, Engine, Outcome, Signal
from .feed import Feeder
from .journal import Journal
from .mt5_adapter import AccountChanged, MT5Client, MT5Error
from .news import load_news
from .paper import PaperBook, Position, Trade
from .risk import DAY, Ledger, OrderPlan, Policy, decide

HTF_EXTRA_DAYS = 120  # H4/H1 ก่อนจุดเริ่ม เพื่อให้ Swing และโซนครบ
SETUP_NAMES = {1: "Buy", 2: "Sell", 3: "Breakout", 4: "Retest", 5: "Reversal", 6: "FVG", 7: "Break"}
DAILY_BREAK = range(20, 24)  # ชั่วโมง UTC ที่ตลาดทองพักรายวัน/ปิดสุดสัปดาห์


class State:
    """ไฟล์สถานะ เขียนแบบแทนที่ทั้งไฟล์ (ไฟล์ไม่ขาดครึ่งเมื่อโปรแกรมดับ)"""

    def __init__(self, path: Path):
        self.path = path
        self.d = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        for k, v in (("signals", {}), ("p3", {}), ("halt", None), ("position", None), ("paper_t", 0)):
            self.d.setdefault(k, v)

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)


class Runner:
    def __init__(self, cfg: dict, client: MT5Client, folder: Path, clock=time.time, read_only: bool = False):
        """read_only (--once): ไม่เปิด ไม่ปิด และไม่ตรวจ/บันทึก position"""
        self.cfg, self.c, self.clock, self.folder = cfg, client, clock, folder
        self.mode, self.read_only = cfg["run"]["mode"], read_only
        if self.mode not in ("dry_run", "demo"):
            raise ValueError("runner ใช้ได้เฉพาะโหมด dry_run และ demo")
        self.journal = Journal(folder)
        self.state = State(folder / f"state_{self.mode}.json")
        self.base = "M5" if cfg["rules"]["m5_mode"] else "M15"
        self.sec = TIMEFRAMES[self.base]
        self.orders = None
        self.events: list = []
        self.last_t = -1
        self.replaying = True
        self.offset = cfg["run"]["server_utc_offset_hours"] * 3600

    # ---------- เริ่มโปรแกรม ----------
    def start(self) -> None:
        self.c.locked = self.state.d.get("account")
        try:
            self.c.connect()
        except AccountChanged:
            raise AccountChanged(f"บัญชีใน MT5 ไม่ใช่บัญชีที่บอทเริ่มไว้ → ไม่เริ่มทำงาน · สลับกลับไปบัญชีเดิม "
                                 f"หรือถ้าตั้งใจเปลี่ยนบัญชีและไม่มีออเดอร์ค้าง ให้ลบ {self.state.path.name} ก่อน") from None
        self.c.locked = self.c.locked or self.c.account_key()
        if not self.read_only:
            self.state.d["account"] = self.c.locked
        self.spec = self.c.read_spec()
        self.rules = rules_from(self.cfg, self.spec.tick_size)
        self.policy = Policy.from_config(self.cfg, self.rules, self.spec.tick_size)
        if self.mode == "demo":
            from .mt5_orders import DemoOrders

            self.orders = DemoOrders(self.c, self.journal.log)
        s, bt = self.state.d, self.cfg["backtest"]
        if s.get("m5_mode", self.rules.m5_mode) != self.rules.m5_mode:
            raise ValueError("m5_mode เปลี่ยนจากที่เริ่มไว้ ต้องลบไฟล์สถานะแล้วเริ่มใหม่ (12.10 ห้ามสลับระหว่างทาง)")
        s["m5_mode"] = self.rules.m5_mode
        now = self.server_now()
        s.setdefault("start_t", int(now // DAY * DAY) - self.cfg["run"]["warmup_days"] * DAY)
        if "ledger" not in s:
            s["ledger"] = Ledger(self.c.account().balance).to_dict()
        self.paper_ledger = Ledger(**s["ledger"])
        self.book = PaperBook(self.spec, self.policy, to_ticks(bt["slippage"], self.spec.tick_size), bt["commission_per_lot"], bt["rollover_hour"])
        if self.mode == "dry_run" and s["position"]:
            p = s["position"]
            self.book.position = Position(OrderPlan(**p["plan"]), p["open_t"], p["fill"], p["deadline"])
        login = str(self.c.account().login)
        self.journal.log("start", mode=self.mode, account="***" + login[-3:], demo=self.c.is_demo(), hedging=self.c.account().margin_mode == 2,
                         spec=asdict(self.spec), config=self.cfg, blockers=self.c.trade_blockers(), utc_offset_s=self.c.utc_offset())
        self.engine = Engine(self.rules, self.events.append)
        self.feeder = Feeder(self.engine)
        if self.mode == "demo" and not self.read_only:
            self.sync_position()
        self.process_new_bars()
        self.replaying = False
        self.state.save()

    def server_now(self) -> float:
        return self.clock() + self.offset

    # ---------- Gate (เรียกจาก Engine) ----------
    def fresh(self, t: int) -> bool:
        """ไม่ตรวจขอบล่าง: แท่งถัดไปเปิดแล้วแปลว่าถึงเวลา t แน่นอน แม้นาฬิกาเครื่องช้ากว่า Server เล็กน้อย"""
        return not self.read_only and self.server_now() - t <= self.cfg["run"]["max_entry_delay_seconds"]

    def position_open(self) -> bool:
        k = str(self.t)
        if k in self.state.d["p3"]:
            return self.state.d["p3"][k]
        if not self.fresh(self.t):
            return False  # สัญญาณที่พลาดไป try_open จะตอบว่าไม่เข้า
        try:
            v = self.book.position is not None if self.mode == "dry_run" else bool(self.c.positions())
        except MT5Error as e:  # ห้ามหลุดออกไปกลางแท่ง: Engine รับแท่งนี้ไปแล้ว · try_open จะปฏิเสธแทน
            self.gate_error = str(e)
            return False
        self.state.d["p3"][k] = v
        return v

    def try_open(self, sig: Signal) -> Outcome:
        done = self.state.d["signals"].get(sig.key)
        if done:
            return Outcome(done["status"], done["codes"], done["text"])
        if not self.fresh(sig.t):
            return Outcome(FAIL_OTHER, ["SYS:สัญญาณผ่านไปแล้วขณะโปรแกรมไม่ได้ทำงาน"])
        try:
            out = Outcome(FAIL_OTHER, [f"SYS:{self.gate_error}"]) if self.gate_error else self._open(sig)
        except Exception as e:  # สถานะไม่ชัดเจน → หยุดเปิดออเดอร์ ไม่เดาต่อ
            self.halt(f"ผิดพลาดระหว่างเปิดออเดอร์: {e}")
            out = Outcome(FAIL_OTHER, ["SYS:ผิดพลาดระหว่างเปิดออเดอร์"], str(e))
        self.state.d["signals"][sig.key] = {"status": out.status, "codes": out.codes, "text": out.text}
        self.state.save()
        self.journal.log("signal", setup=sig.setup, dir=sig.dir, t=sig.t, status=out.status, codes=out.codes, text=out.text, plan=sig.plan_id)
        print(f"  สัญญาณ Setup {sig.setup} {SETUP_NAMES[sig.setup]}: {out.status} {' · '.join(out.codes)} {out.text}")
        return out

    def system_blockers(self) -> list[str]:
        out = []
        if (self.folder / self.cfg["files"]["stop_file"]).exists():
            out.append("SYS:มีไฟล์ STOP")
        if entries_blocked(self.server_now()):
            out.append("SYS:ใกล้เวลาตลาดปิดเร็ว (config/early_close.toml)")
        if self.state.d["halt"]:
            out.append(f"SYS:หยุดเพราะผิดปกติ ({self.state.d['halt']})")
        out += [f"SYS:{b}" for b in self.c.trade_blockers()]
        if self.c.utc_offset() != self.offset:
            out.append("SYS:เวลา Server ไม่ตรงกับที่ตั้งไว้ หรือวัดไม่ได้")
        new = self.c.read_spec()
        fixed = ("tick_size", "tick_value", "volume_min", "volume_step", "digits")
        if any(getattr(new, f) != getattr(self.spec, f) for f in fixed):
            self.halt("ค่าของสัญญาเปลี่ยนกะทันหัน")
            out.append("SYS:ค่าของสัญญาเปลี่ยน")
        if self.gap:
            out.append(f"SYS:แท่งขาดช่วงผิดปกติใกล้ {self.gap}")
        return out

    def _open(self, sig: Signal) -> Outcome:
        blockers = self.system_blockers()
        if blockers:
            return Outcome(FAIL_OTHER, blockers)
        ledger = self.paper_ledger if self.mode == "dry_run" else self.orders.ledger(sig.t)
        d = decide(sig, self.c.tick().quote, self.policy, self.spec, ledger, load_news(self.cfg, self.offset))
        if d.outcome.status != OPENED:
            return d.outcome
        bad = self.c.precheck(d.order, self.spec)
        if bad:
            return Outcome(FAIL_OTHER, bad, d.outcome.text)
        if self.mode == "dry_run":
            pos = self.book.open(d.order, sig.t)
            ledger.on_open(sig.t)
            self._save_position(d.order, sig.t, pos.fill, pos.deadline)
            return Outcome(OPENED, [], "[จำลอง] " + d.outcome.text)
        pos, problem = self.orders.open(d.order, self.spec)
        if problem.startswith("SYS"):
            self.halt(problem)
        if pos is None:
            return Outcome(FAIL_OTHER, [problem], d.outcome.text)
        self._save_position(d.order, sig.t, to_ticks(pos.price_open, self.spec.tick_size), self.policy.close_deadline(sig.t), pos.identifier, problem)
        return Outcome(OPENED, [], d.outcome.text)

    def _save_position(self, plan: OrderPlan, t: int, fill: int, deadline: int | None, ident: int = 0, problem: str = "") -> None:
        self.state.d["position"] = {"plan": asdict(plan), "open_t": t, "fill": fill, "deadline": deadline, "id": ident, "problem": problem}
        self.state.d["ledger"] = self.paper_ledger.to_dict()
        self.state.save()

    def halt(self, why: str) -> None:
        self.state.d["halt"] = why
        self.state.save()
        self.journal.log("halt", reason=why)
        print(f"!! หยุดเปิดออเดอร์ใหม่: {why} (ตรวจแล้วใช้ --clear-halt)")

    # ---------- แท่งใหม่ ----------
    def _history(self) -> dict[str, list]:
        now, start = self.server_now(), self.state.d["start_t"]
        first = self.last_t < 0
        out = {}
        names = ["H4", "H1", "M15"] + (["M5"] if self.base == "M5" else [])
        for n in names:
            sec = TIMEFRAMES[n]
            a = start - (HTF_EXTRA_DAYS * DAY if n in ("H4", "H1") else 0) if first else self.last_t - 100 * sec
            rows = self.c.raw_rates(n, min(99999, int((now - a) / sec) + 10))
            # แท่ง H4/H1 ที่ยังไม่ปิดถูกตัดโดย Feeder (ดูเวลาปิดเทียบกับแท่งฐาน)
            bars = to_bars(rows, self.spec.tick_size, self.c.point)
            out[n] = [b for b in bars if b.t >= a]
        out[self.base] = out[self.base][:-1]  # index 0 ของ MT5 = แท่งที่ยังไม่ปิด
        return out

    def _find_gap(self, seq: list) -> str | None:
        """แท่งขาดในวันล่าสุด ที่ไม่ใช่เวลาพักรายวัน/สุดสัปดาห์"""
        for a, b in zip(seq, seq[1:]):
            if b.t - a.t > self.sec and b.t > seq[-1].t - DAY and (a.t // 3600) % 24 not in DAILY_BREAK:
                if b.t // DAY == a.t // DAY:
                    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(a.t))
        return None

    def process_new_bars(self) -> int:
        head = self.c.raw_rates(self.base, 2)
        if self.last_t >= 0 and int(head[-1]["time"]) <= self.last_t + self.sec:
            return 0
        bars = self._history()
        self.c.check_account()  # แท่งต้องมาจากบัญชีที่ล็อกไว้
        new = [b for b in bars[self.base] if b.t > self.last_t]
        self.gap = self._find_gap(bars[self.base][-100:])
        if self.gap and not self.replaying:
            self.journal.log("gap", near=self.gap)
        step = self.feeder.step_m5 if self.base == "M5" else self.feeder.step_m15
        for b in new:
            self.t, self.gate_error = b.t + self.sec, None
            if self.mode == "dry_run" and b.t >= self.state.d["paper_t"]:
                self._paper_bar(b)
            step(bars, b, self)
            self.last_t = b.t
            if not self.replaying:
                self._log_bar(b)
            self.events.clear()
        self.state.save()
        return len(new)

    def _paper_bar(self, b) -> None:
        self.state.d["paper_t"] = b.t + self.sec
        self.paper_ledger.roll(b.t)
        pos = self.book.position
        if pos and b.t >= pos.open_t:
            tr = self.book.on_bar(b, self.sec)
            if tr:
                self.paper_ledger.on_close(tr.close_t, tr.net)
                self.state.d["position"] = None
                self._journal_paper(tr)
        self.state.d["ledger"] = self.paper_ledger.to_dict()

    def _log_bar(self, b) -> None:
        snap = self.engine.snapshot(self.spec.tick_size)
        ev = [{"side": "Buy" if e.dir > 0 else "Sell", "kind": e.kind, "code": e.code, "plan": e.plan, "text": e.text} for e in self.events]
        self.journal.log("bar", t=self.t, close=round(b.c * self.spec.tick_size, self.spec.digits), **snap, events=ev)
        when = time.strftime("%m-%d %H:%M", time.gmtime(self.t))
        print(f"{when} UTC ปิด {b.c * self.spec.tick_size:.2f} | H4 {snap['H4']} H1 {snap['H1']} | แผน {len(snap['plans'])}")
        for p in snap["plans"]:
            print(f"  แผน {p['side']} Setup {p['setup']}: {p['waiting']} ({p['bars']}/{self.rules.max_wait} แท่ง)")
        for e in ev:
            if e["kind"] in ("start", "cancel", "opened"):
                print(f"  {e['side']} {e['code']} {e['text']}")

    # ---------- Position ----------
    def _journal_paper(self, tr: Trade) -> None:
        k, p = self.spec.tick_size, tr.plan
        self.journal.trade(tr.open_t, f"{p.setup} {SETUP_NAMES[p.setup]} [จำลอง]", round(tr.fill * k, 3), round(p.sl * k, 3), round(p.tp * k, 3), p.lot, tr.r, tr.net, "✓",
                           f"จบที่ {tr.reason} · Entry แผน {p.entry * k:.3f}")
        print(f"  ออเดอร์จำลองปิดที่ {tr.reason}: {tr.r:+.2f}R")

    def sync_position(self) -> None:
        """demo: ตรวจ position กับแผน, ปิดตามเวลา P5, บันทึก Journal เมื่อปิดแล้ว"""
        saved, live = self.state.d["position"], self.c.positions()
        if saved is None:
            if live:
                self.halt("พบ position ที่มี magic ของบอทแต่ไม่มีแผนในไฟล์สถานะ")
            return
        k, plan = self.spec.tick_size, OrderPlan(**saved["plan"])
        mine = [p for p in live if p.identifier == saved["id"]]
        if mine:
            p = mine[0]
            if not saved["problem"] and (abs(p.sl - plan.sl * k) > k / 2 or abs(p.tp - plan.tp * k) > k / 2 or p.volume != plan.lot):
                saved["problem"] = "SL/TP/Lot ถูกแก้จากภายนอก"
                self.halt(saved["problem"])
            if (saved["deadline"] and self.server_now() >= saved["deadline"]) or must_be_flat(self.server_now()):
                if self.orders.close(p):
                    saved["closed_by_bot"] = True
                else:
                    self.journal.log("alert", reason="P5: ปิด position ไม่สำเร็จ จะลองใหม่รอบถัดไป")
                    print("!! P5: ปิด position ไม่สำเร็จ")
                self.state.save()
            return
        res = self.orders.position_result(saved["id"])
        if res is None:
            return  # ประวัติยังไม่มา รอรอบถัดไป
        net, _, px, reason = res
        m = self.c.mt5
        how = {m.DEAL_REASON_SL: "SL", m.DEAL_REASON_TP: "TP"}.get(reason, "P5" if saved.get("closed_by_bot") else "ปิดจากภายนอก")
        bad = saved["problem"] or (how if how == "ปิดจากภายนอก" else "")
        self.journal.trade(saved["open_t"], f"{plan.setup} {SETUP_NAMES[plan.setup]}", round(saved["fill"] * k, 3), round(plan.sl * k, 3), round(plan.tp * k, 3), plan.lot,
                           net / plan.risk_money, net, f"✗ {bad}" if bad else "✓", f"จบที่ {how} ราคา {px} · Entry แผน {plan.entry * k:.3f}")
        self.state.d["position"] = None
        self.state.save()

    def poll(self) -> None:
        if not self.c.alive():
            raise MT5Error("การเชื่อมต่อหลุด")
        self.c.check_account()
        if self.mode == "demo":
            self.sync_position()
        self.process_new_bars()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--once", action="store_true", help="อุ่นเครื่อง ประเมินแท่งล่าสุด แสดงสถานะ แล้วจบ (ไม่ส่งออเดอร์)")
    ap.add_argument("--clear-halt", action="store_true")
    a = ap.parse_args()
    cfg = load(live=True)
    folder = ROOT / cfg["files"]["runtime_dir"]
    folder.mkdir(parents=True, exist_ok=True)
    lock = open(ROOT / load()["files"]["runtime_dir"] / "lock", "w")  # ที่เดียวทุก variant: รันได้ทีละตัว
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        print("มี handbook_bot รันอยู่แล้ว")
        return 1
    run = Runner(cfg, MT5Client(cfg), folder, read_only=a.once)
    if a.clear_halt:
        run.state.d["halt"] = None
        run.state.save()
    try:
        run.start()
    except MT5Error as e:
        print(f"!! {e}")
        return 1
    print(f"handbook_bot โหมด {run.mode} · {cfg['run']['live_variant'] or 'กฎตำรา'} · Setup {cfg['rules']['enabled_setups']} · เสี่ยง {cfg['risk']['risk_pct']}% · {run.c.symbol} · ป้อนแท่งย้อนหลังแล้ว {run.engine.views[1].m15.i + 1} แท่ง · ล็อกบัญชี ***{str(run.c.account().login)[-3:]}")
    if run.state.d["halt"]:
        print(f"!! หยุดเปิดออเดอร์ค้างอยู่: {run.state.d['halt']}")
    miss = load_news(cfg, run.offset).missing(int(run.server_now()))
    if miss:
        print(f"!! ปฏิทินข่าวไม่ครอบคลุมวันนี้: {', '.join(miss)} → ไม่เปิดออเดอร์")
    print("สิ่งที่กันการเปิดออเดอร์ตอนนี้:", run.system_blockers() or "ไม่มี")
    print(json.dumps(run.engine.snapshot(run.spec.tick_size), ensure_ascii=False, indent=1))
    if a.once:
        run.c.shutdown()
        return 0
    wait = cfg["run"]["poll_seconds"]
    try:
        while True:
            try:
                run.poll()
                wait = cfg["run"]["poll_seconds"]
            except MT5Error as e:
                run.journal.log("error", error=str(e))
                print(f"!! {e} → ต่อใหม่ใน {wait} วินาที")
                time.sleep(wait)
                wait = min(wait * 2, 60)
                try:
                    run.c.connect()
                except MT5Error:
                    pass
                continue
            except Exception as e:
                run.halt(f"exception: {type(e).__name__}: {e}")
                raise
            time.sleep(cfg["run"]["poll_seconds"])
    except KeyboardInterrupt:
        print("หยุดโปรแกรม")
    finally:
        run.state.save()
        run.c.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
