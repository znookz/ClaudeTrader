"""หน้าต่างถามเหตุผลเข้าไม้ (รันเป็น process แยก) · รับคำขอเป็น JSON ใน argv พิมพ์คำตอบเป็น JSON หรือ null เมื่อข้าม"""
import ctypes
import json
import sys
import tkinter as tk

from tools.console import use_utf8_output

FONT = ("Segoe UI", 11)
EDGE = 24  # ระยะจากขอบจอ
TASKBAR = 72


class NoteWindow:
    def __init__(self, root: tk.Tk, request: dict):
        self.root, self.limit, self.answer = root, request["max_length"], None
        root.title("สมุดบันทึก: เข้าไม้นี้เพราะอะไร")
        root.resizable(False, False)
        root.attributes("-topmost", True)
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        body = tk.Frame(root, padx=16, pady=12)
        body.pack()
        tk.Label(body, text=request["title"], font=(FONT[0], 12, "bold")).pack(anchor="w", pady=(0, 6))
        self.setup = tk.StringVar(root, value="")
        for name in request["setups"]:
            # tristatevalue ปกติเป็น "" ซึ่งตรงกับ "ยังไม่เลือก" ทำให้ทุกข้อดูเหมือนถูกเลือก
            tk.Radiobutton(body, text=name, value=name, variable=self.setup, tristatevalue="?", font=FONT, command=self.refresh).pack(anchor="w")
        tk.Label(body, text="จดสั้น ๆ (ไม่บังคับ)", font=FONT).pack(anchor="w", pady=(8, 2))
        self.note = tk.StringVar(root, value="")
        check = (root.register(lambda text: len(text) <= self.limit), "%P")
        self.entry = tk.Entry(body, textvariable=self.note, width=40, font=FONT, validate="key", validatecommand=check)
        self.entry.pack(fill="x")
        buttons = tk.Frame(body)
        buttons.pack(fill="x", pady=(12, 0))
        self.save_button = tk.Button(buttons, text="บันทึก", width=10, font=FONT, state="disabled", command=self.save)
        self.save_button.pack(side="right")
        tk.Button(buttons, text="ข้าม", width=10, font=FONT, command=root.destroy).pack(side="right", padx=(0, 8))
        root.bind("<Return>", lambda _: self.save())
        root.bind("<Escape>", lambda _: root.destroy())
        # มุมขวาล่าง ไม่บังกลางกราฟ
        root.update_idletasks()
        root.geometry(f"+{root.winfo_screenwidth() - root.winfo_reqwidth() - EDGE}+{root.winfo_screenheight() - root.winfo_reqheight() - TASKBAR}")

    def refresh(self) -> None:
        self.save_button.config(state="normal")

    def save(self) -> None:
        if self.setup.get():
            self.answer = {"setup": self.setup.get(), "note": self.note.get().strip()}
            self.root.destroy()


def main() -> None:
    use_utf8_output()
    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()  # ตัวหนังสือไม่เบลอเมื่อ Windows ขยายจอ
    in_use = user32.GetForegroundWindow()
    root = tk.Tk()
    window = NoteWindow(root, json.loads(sys.argv[1]))
    root.wait_visibility()
    root.update()
    user32.SetForegroundWindow(in_use)  # คืนแป้นพิมพ์ให้หน้าต่างเดิม เพราะผู้ใช้อาจกำลังพิมพ์ SL อยู่ใน MT5
    root.mainloop()
    print(json.dumps(window.answer, ensure_ascii=False))


if __name__ == "__main__":
    main()
