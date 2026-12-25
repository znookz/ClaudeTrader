"""สมุดบันทึกไม้ที่เทรดเอง: อ่าน MT5 อย่างเดียว ไม่ส่ง ไม่แก้ ไม่ปิดออเดอร์

python -m tools.manual_journal           อ่านประวัติครั้งเดียวแล้วสรุป
python -m tools.manual_journal --watch   เฝ้าต่อเนื่อง บันทึกเมื่อไม้ปิด เตือนเมื่อเสี่ยงเกินเพดาน และถามเหตุผลเข้าไม้
python -m tools.manual_journal --notes   ถามเหตุผลของไม้ล่าสุดที่ยังไม่มี"""
import argparse
import ctypes
import json
import subprocess
import threading
import time
import tomllib
from datetime import datetime, timezone

from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT, load_market_config
from tools.report.daily import load_report_config
from tools.risk.config import load_risk_config

from .alerts import AlertTracker, find_alerts
from .notes import NoteBook, Prompter, launch, read_answer
from .reader import ReadError, account_key, live_positions, read_trades
from .summary import merge_csv, render, write_text

CONFIG = REPO_ROOT / "config" / "manual_journal.toml"


def load_config() -> tuple[dict, dict]:
    """(ค่าตั้ง, เพดาน) · เพดานมาจาก risk.toml เว้นแต่ผู้ใช้ตั้ง [limits] แยกไว้"""
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    return cfg, {**load_risk_config()["limits"], **cfg.get("limits", {})}


def terminal_running() -> bool:
    """initialize() จะเปิด MT5 ขึ้นมาเองถ้าปิดอยู่ จึงเช็กก่อน ไม่ให้เด้งกลับมาหลังผู้ใช้ปิด"""
    done = subprocess.run(["tasklist", "/FI", "IMAGENAME eq terminal64.exe", "/NH"], capture_output=True, text=True, errors="replace",
                          creationflags=subprocess.CREATE_NO_WINDOW)
    return "terminal64.exe" in done.stdout


def connect(mt5) -> None:
    if not terminal_running():
        raise ReadError("MT5 ปิดอยู่ กรุณาเปิดและ login ก่อน")
    if not mt5.initialize():
        raise ReadError(f"ต่อ MT5 ไม่ได้: {mt5.last_error()}")


def popup(text: str) -> None:
    flags = 0x30 | 0x10000 | 0x40000  # ไอคอนเตือน, ขึ้นหน้าสุด
    threading.Thread(target=ctypes.windll.user32.MessageBoxW, args=(0, text, "เตือนความเสี่ยง (ไม้ที่เทรดเอง)", flags), daemon=True).start()


class Journal:
    def __init__(self, mt5, cfg: dict, limits: dict, server_timezone: str, display_timezone: str, folder=None):
        self.mt5, self.cfg, self.limits = mt5, cfg, limits
        self.server_tz, self.display_tz = server_timezone, display_timezone
        self.magic = cfg["run"]["manual_magic"]
        self.dir = folder or REPO_ROOT / cfg["files"]["dir"]
        self.state_file = self.dir / "state.json"
        self.first_sl = json.loads(self.state_file.read_text(encoding="utf-8")) if self.state_file.exists() else {}
        self.notes = NoteBook(self.dir / "notes.json")
        a = cfg["alerts"]
        self.tracker = AlertTracker(a["no_sl_grace_seconds"], a["repeat_when_risk_grows"])
        self.account, self.open_ids, self.unresolved, self.refreshed = None, None, set(), 0.0
        self.closed_seen: set[str] | None = None
        self.rows: list[dict] = []

    def positions(self):
        """ไม้มือที่เปิดอยู่ พร้อมจำ SL แรกที่เห็น (ใช้เมื่อตั้ง SL หลังเปิดไม้)"""
        info = self.mt5.account_info()
        if info is None:
            raise ReadError(f"อ่านบัญชีไม่ได้: {self.mt5.last_error()}")
        key = account_key(info)
        if key != self.account:
            self.account, self.open_ids, self.unresolved, self.closed_seen = key, None, set(), None
        live = live_positions(self.mt5, self.magic)
        known = self.first_sl.setdefault(key, {})
        new = {str(p.id): p.sl for p in live if p.sl and str(p.id) not in known}
        if new:
            known.update(new)
            write_text(self.state_file, json.dumps(self.first_sl, indent=1))
        return live

    def refresh(self, live) -> tuple[str, list[dict]]:
        """อ่านประวัติใหม่ เขียนไฟล์ · คืน (ข้อความสรุป, ไม้ที่เพิ่งปิด)"""
        self.notes.reload()
        trades = read_trades(self.mt5, self.magic, self.first_sl.get(self.account, {}), self.server_tz, datetime.now(timezone.utc))
        self.rows = rows = [x for x in merge_csv(self.dir / "trades.csv", trades, self.notes.get) if x["account"] == self.account]
        text = render(rows, [t for _, t in find_alerts(live, self.limits).values()], self.limits, self.cfg["summary"], self.display_tz)
        write_text(self.dir / "summary.md", text)
        closed = {x["position_id"] for x in rows if x["status"] == "closed"}
        fresh = [] if self.closed_seen is None else [x for x in rows if x["position_id"] in closed - self.closed_seen]
        self.closed_seen = closed
        self.unresolved -= {int(i) for i in closed}
        return text, fresh

    def check(self, now: float):
        """คืน (ไม้ที่เปิดอยู่, คำเตือนใหม่) · แยกจากการเขียนไฟล์ เพื่อให้เตือนได้แม้ CSV เปิดค้างใน Excel"""
        live = self.positions()
        return live, self.tracker.update(find_alerts(live, self.limits), now)

    def record(self, live, now: float) -> list[dict]:
        """อ่านประวัติเมื่อไม้เปลี่ยน มีโน้ตใหม่ หรือครบเวลา · คืนไม้ที่เพิ่งปิด"""
        ids, noted = {p.id for p in live}, self.notes.dirty
        self.notes.flush()
        if noted:
            self.refreshed = float("-inf")
        if self.open_ids is not None:
            self.unresolved |= self.open_ids - ids  # ประวัติอาจมาช้ากว่าไม้ที่หายไป จึงอ่านซ้ำจนเจอ
        if ids == self.open_ids and not self.unresolved and now - self.refreshed < self.cfg["run"]["refresh_seconds"]:
            return []
        _, closed = self.refresh(live)
        self.open_ids, self.refreshed = ids, now
        return closed


def describe(side: str, lots, symbol: str, entry) -> str:
    return f"{side} {float(lots):g} {symbol} ที่ {float(entry):g}"


def ask_reasons(journal: Journal, prompter: Prompter, live) -> None:
    """ถามไม้ที่เปิดอยู่และยังไม่มีเหตุผล แล้วเก็บคำตอบที่กลับมา"""
    for p in live:
        if journal.notes.get(journal.account, p.id) is None:
            prompter.offer(journal.account, p.id, describe(p.side, p.lots, p.symbol, p.entry))
    try:
        done = prompter.poll()
    except (RuntimeError, ValueError) as e:
        print(f"{datetime.now():%H:%M:%S} !! หน้าต่างจดเหตุผลมีปัญหา ({e}) จดทีหลังได้ด้วย --notes")
        return
    if done:
        account, position_id, answer = done
        journal.notes.add(account, position_id, answer, account == journal.account and position_id in {p.id for p in live})


def fill_notes(journal: Journal) -> None:
    """--notes: ถามทีละไม้ ใหม่ไปเก่า"""
    live = journal.positions()
    journal.refresh(live)
    missing = [x for x in journal.rows if not x["setup"]][-journal.cfg["summary"]["recent_trades"]:][::-1]
    print(f"มี {len(missing)} ไม้ที่ยังไม่มีเหตุผล")
    for x in missing:
        title = f"{describe(x['side'], x['lots'], x['symbol'], x['entry'])} · เปิด {x['open_utc'][5:16]} UTC"
        answer = read_answer(launch(title, journal.cfg["notes"]))
        if answer:
            journal.notes.add(x["account"], x["position_id"], answer, int(x["position_id"]) in {p.id for p in journal.positions()})
            journal.notes.flush()


def watch(journal: Journal, mt5) -> None:
    prompter = Prompter(journal.cfg["notes"])
    try:
        loop(journal, mt5, prompter)
    finally:
        prompter.close()


def loop(journal: Journal, mt5, prompter: Prompter) -> None:
    run, problem = journal.cfg["run"], None
    lim = journal.limits
    print(f"เฝ้าไม้ที่เทรดเอง · เพดาน {lim['risk_per_trade_pct']:g}% ต่อไม้, รวม {lim['max_total_risk_pct']:g}% · Ctrl+C เพื่อหยุด")
    while True:
        try:
            if mt5.account_info() is None:
                connect(mt5)
            now = time.monotonic()
            live, messages = journal.check(now)
            for m in messages:
                print(f"{datetime.now():%H:%M:%S} !! {m}")
            if messages and journal.cfg["alerts"]["popup"]:
                popup("\n\n".join(messages))
            if journal.cfg["notes"]["ask"]:
                ask_reasons(journal, prompter, live)
            closed = journal.record(live, now)
            if problem:
                print(f"{datetime.now():%H:%M:%S} กลับมาทำงานปกติ")
            problem = None
            for x in closed:
                r = f"{float(x['r']):+.2f}R" if x["r"] else "ไม่รู้ R"
                print(f"{datetime.now():%H:%M:%S} ปิดแล้ว {x['side']} {x['lots']} {x['symbol']}: {float(x['net_usd']):+,.2f} USD ({r})")
        except (ReadError, OSError) as e:
            if str(e) != problem:
                problem = str(e)
                print(f"{datetime.now():%H:%M:%S} !! มีปัญหา จะลองใหม่เรื่อย ๆ: {problem}")
        time.sleep(run["poll_seconds"])


def main() -> int:
    use_utf8_output()
    parser = argparse.ArgumentParser(description="สมุดบันทึกไม้ที่เทรดเอง (อ่าน MT5 อย่างเดียว)")
    parser.add_argument("--watch", action="store_true", help="เฝ้าต่อเนื่องและเตือนเมื่อเสี่ยงเกินเพดาน")
    parser.add_argument("--notes", action="store_true", help="จดเหตุผลของไม้ที่ยังไม่มี")
    args = parser.parse_args()
    import MetaTrader5 as mt5

    cfg, limits = load_config()
    journal = Journal(mt5, cfg, limits, load_market_config()["broker"]["server_timezone"], load_report_config()["daily"]["display_timezone"])
    try:
        if args.watch:
            watch(journal, mt5)
        connect(mt5)
        if args.notes:
            fill_notes(journal)
        print(journal.refresh(journal.positions())[0])
        print(f"บันทึกไว้ที่ {journal.dir}")
    except (ReadError, RuntimeError, OSError) as e:
        print(f"!! {e}")
        return 1
    except KeyboardInterrupt:
        print("หยุดแล้ว")
    finally:
        mt5.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
