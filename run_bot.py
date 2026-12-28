"""เมนูเปิด/ปิดบอท: ดับเบิลคลิกไฟล์นี้ได้เลย (ต้องเปิด MT5 บัญชี demo ไว้ก่อน)

ใช้เฉพาะ standard library เพื่อให้ Python ตัวไหนก็เปิดเมนูได้ ส่วนบอทรันด้วย .venv ของโปรเจกต์"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"

# (ชื่อ, คำสั่งหลัง python -m)
BOTS = [
    ("บอทหลัก (กลยุทธ์ใน config/execution.toml)", ["tools.execution.bot", "--send-orders"]),
    ("handbook_bot (ตามตำรา · โหมดตาม config/handbook_bot.toml)", ["handbook_bot.runner"]),
    ("lab_bot (ทดลอง M1)", ["lab_bot", "--send-orders"]),
    ("signal_bot (ตาม CT_Signal · สัญญาณละ 1 ไม้ สูงสุด 4)", ["signal_bot", "--send-orders"]),
]
# ไม่ใช่บอทเทรด: อ่าน MT5 อย่างเดียว · "เปิดบอททั้งหมด" ไม่รวมตัวนี้
JOURNAL = ("สมุดบันทึกไม้ที่เทรดเอง (อ่านอย่างเดียว + เตือนความเสี่ยง)", ["tools.manual_journal", "--watch"])
PROGRAMS = [*BOTS, JOURNAL]


def powershell(script: str) -> str:
    done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(done.stderr.strip() or "เรียก PowerShell ไม่สำเร็จ")
    return done.stdout


def running() -> list[list[int]]:
    """PID ของแต่ละบอทที่รันอยู่ (ตามลำดับใน PROGRAMS) · อ่านไม่ได้ = error เพื่อไม่ให้เปิดซ้อน"""
    out = powershell("$ErrorActionPreference='Stop'; Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                     "ForEach-Object { \"$($_.ProcessId)|$($_.CommandLine)\" }")
    found: list[list[int]] = [[] for _ in PROGRAMS]
    for line in out.splitlines():
        pid, _, command = line.partition("|")
        words = command.split()
        for i, (_, args) in enumerate(PROGRAMS):
            if any(a == "-m" and b == args[0] for a, b in zip(words, words[1:])):
                found[i].append(int(pid))
    return found


def start(indexes: list[int]) -> None:
    pids = running()
    for i in indexes:
        name, args = PROGRAMS[i]
        if pids[i]:
            print(f"  ข้าม {name}: รันอยู่แล้ว")
            continue
        # cmd /k: หน้าต่างไม่ปิดเอง ถ้าบอทล้มจะยังอ่านข้อความได้
        subprocess.Popen(["cmd", "/k", str(PYTHON), "-m", *args], cwd=ROOT, creationflags=subprocess.CREATE_NEW_CONSOLE)
        print(f"  เปิด {name} ในหน้าต่างใหม่")


def status() -> None:
    for (name, _), pids in zip(PROGRAMS, running()):
        print(f"  [{'รันอยู่' if pids else 'ปิดอยู่'}] {name}")


def stop() -> None:
    pids = [p for group in running() for p in group]
    if not pids:
        print("  ไม่มีบอทรันอยู่")
        return
    print("  ไม้ที่เปิดอยู่จะไม่ถูกปิด (เหลือแค่ SL/TP ที่โบรกเกอร์) และบอทจะไม่ปิดให้ตอน 20:45 UTC")
    if input("  พิมพ์ y เพื่อปิดบอททั้งหมด: ").strip().lower() != "y":
        return
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    left = sum(map(len, running()))
    print("  ปิดแล้ว (หน้าต่างที่ค้างอยู่กดปิดได้เลย)" if not left else f"  !! ยังเหลือ {left} process")


def main() -> None:
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if not PYTHON.exists():
        print(f"ไม่พบ {PYTHON}")
        return
    after = len(BOTS) + 2  # เลขเมนูถัดจากบอทตัวสุดท้าย
    menu = {"1": lambda: start(list(range(len(BOTS)))), **{str(i + 2): lambda i=i: start([i]) for i in range(len(BOTS))},
            str(after): status, str(after + 1): stop, str(after + 2): lambda: start([len(BOTS)])}
    while True:
        print("\n===== ClaudeTrader (demo) =====")
        print("1) เปิดบอททั้งหมด")
        for n, (name, _) in enumerate(BOTS, start=2):
            print(f"{n}) เปิดเฉพาะ {name}")
        print(f"{after}) ดูสถานะ")
        print(f"{after + 1}) ปิดบอททั้งหมด (รวมสมุดบันทึก)")
        print(f"{after + 2}) เปิด{JOURNAL[0]}")
        print("0) ออกจากเมนู (บอทยังรันต่อ)")
        choice = input("เลือก: ").strip()
        if choice == "0":
            return
        if choice in menu:
            try:
                menu[choice]()
            except (RuntimeError, OSError) as e:
                print(f"  !! {e}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        pass
    except Exception:
        import traceback

        traceback.print_exc()
        input("กด Enter เพื่อปิด")
