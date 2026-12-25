"""เหตุผลเข้าไม้: เก็บโน้ต และเปิดหน้าต่างถามทีละไม้โดยไม่หยุดการเตือน"""
import json
import subprocess
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from tools.data.config import REPO_ROOT

from .summary import write_text

WINDOW_MODULE = "tools.manual_journal.note_window"


class NoteBook:
    """notes.json: บัญชี → position id → {setup, note, noted_utc, while_open} · setup ว่าง = กดข้าม"""

    def __init__(self, path: Path):
        self.path, self.pending = path, {}  # pending = คำตอบที่ยังไม่ได้เขียนลงไฟล์
        self.reload()

    @property
    def dirty(self) -> bool:
        return bool(self.pending)

    def reload(self) -> None:
        """อ่านไฟล์ใหม่เสมอ: --notes ในอีกหน้าต่างอาจเพิ่งเขียน"""
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        for account, entries in self.pending.items():
            self.data.setdefault(account, {}).update(entries)

    def get(self, account: str, position_id) -> dict | None:
        return self.data.get(account, {}).get(str(position_id))

    def add(self, account: str, position_id, answer: dict | None, while_open: bool) -> None:
        answer = answer or {}
        entry = {"setup": answer.get("setup", ""), "note": " ".join(answer.get("note", "").split()),
                 "noted_utc": f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}", "while_open": while_open}
        for store in (self.pending, self.data):
            store.setdefault(account, {})[str(position_id)] = entry

    def flush(self) -> None:
        """เขียนไม่สำเร็จ = คำตอบยังอยู่ใน pending แล้วลองใหม่รอบถัดไป"""
        if self.pending:
            self.reload()
            write_text(self.path, json.dumps(self.data, indent=1, ensure_ascii=False))
            self.pending = {}


def launch(title: str, cfg: dict) -> subprocess.Popen:
    """แยก process: tkinter ค้างหรือถูกเปิดทิ้งไว้ก็ไม่กระทบการเฝ้าความเสี่ยง"""
    request = json.dumps({"title": title, "setups": cfg["setups"], "max_length": cfg["note_max_length"]})
    return subprocess.Popen([sys.executable, "-m", WINDOW_MODULE, request], cwd=REPO_ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)


def read_answer(process) -> dict | None:
    """คำตอบ หรือ None เมื่อกดข้าม · หน้าต่างล้ม = RuntimeError"""
    out, err = process.communicate()
    if process.returncode:
        raise RuntimeError((err.strip().splitlines() or ["ไม่ทราบสาเหตุ"])[-1])
    return json.loads(out)


class Prompter:
    """ถามทีละไม้ · แต่ละไม้ถามครั้งเดียวต่อการเปิดโปรแกรม"""

    def __init__(self, cfg: dict, opener=launch):
        self.cfg, self.opener = cfg, opener
        self.asked, self.queue, self.current = set(), deque(), None

    def offer(self, account: str, position_id: int, title: str) -> None:
        if (account, position_id) not in self.asked:
            self.asked.add((account, position_id))
            self.queue.append((account, position_id, title))

    def poll(self) -> tuple[str, int, dict | None] | None:
        """เปิดหน้าต่างถัดไปถ้าว่าง · คืน (บัญชี, position id, คำตอบ) เมื่อผู้ใช้ตอบแล้ว"""
        done = None
        if self.current and self.current[2].poll() is not None:
            account, position_id, process = self.current
            self.current = None
            done = (account, position_id, read_answer(process))
        if not self.current and self.queue:
            account, position_id, title = self.queue.popleft()
            self.current = (account, position_id, self.opener(title, self.cfg))
        return done

    def close(self) -> None:
        if self.current:
            self.current[2].terminate()
