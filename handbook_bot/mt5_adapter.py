"""ชั้นบาง ๆ ที่คุยกับ MT5: อ่านข้อมูล ตรวจสิทธิ์ และ order_check เท่านั้น

การส่งออเดอร์อยู่ใน mt5_orders.py ซึ่งโหลดเฉพาะโหมด demo · ชื่อฟังก์ชัน/ค่าคงที่ตรวจกับแพ็กเกจ 5.0.6231 แล้ว"""
import hashlib
import time
from dataclasses import dataclass

from .config import to_ticks
from .risk import ContractSpec, OrderPlan, Quote

FILLING_FOK_BIT, FILLING_IOC_BIT = 1, 2  # bit ของ symbol_info().filling_mode
SWAP_MODE_POINTS = 1
MAX_COMMENT = 29  # API ปฏิเสธคำสั่งที่ comment ยาวกว่านี้ (วัดด้วย order_check 2026-12-22)


class MT5Error(RuntimeError):
    pass


class AccountChanged(MT5Error):
    """MT5 login อยู่กับบัญชีอื่นที่ไม่ใช่บัญชีที่บอทล็อกไว้"""


@dataclass
class Tick:
    quote: Quote
    t: float  # วินาที เวลา Server


class MT5Client:
    def __init__(self, cfg: dict, mt5=None, clock=time.time):
        if mt5 is None:
            import MetaTrader5 as mt5
        self.mt5, self.cfg, self.clock = mt5, cfg, clock
        self.symbol, self.magic = cfg["run"]["symbol"], cfg["run"]["magic"]
        self.point = self.tick_size = 0.0
        self.locked: str | None = None  # รหัสย่อของบัญชีที่บอทผูกไว้

    # ---------- เชื่อมต่อ ----------
    def connect(self) -> None:
        """ใช้ session ของ terminal ที่ login อยู่แล้ว ไม่มีข้อมูลลับในโค้ด"""
        m = self.mt5
        if not m.initialize():
            raise MT5Error(f"ต่อ MT5 ไม่ได้: {m.last_error()}")
        self.check_account()  # ก่อนอ่านค่าสัญญา: บัญชีอื่นอาจมีค่าไม่เท่ากัน
        for name in ("H4", "H1", "M15", "M5"):
            if not hasattr(m, f"TIMEFRAME_{name}"):
                raise MT5Error(f"แพ็กเกจไม่มี TIMEFRAME_{name}")
        if not m.symbol_select(self.symbol, True):
            raise MT5Error(f"ไม่พบสัญลักษณ์ {self.symbol}: {m.last_error()}")
        info = self._info()
        self.point, self.tick_size = info.point, info.trade_tick_size

    def shutdown(self) -> None:
        self.mt5.shutdown()

    def alive(self) -> bool:
        t = self.mt5.terminal_info()
        return t is not None and t.connected and self.mt5.account_info() is not None

    def _need(self, value, what: str):
        if value is None:
            raise MT5Error(f"{what}: {self.mt5.last_error()}")
        return value

    def _info(self):
        return self._need(self.mt5.symbol_info(self.symbol), "symbol_info")

    def account(self):
        return self._need(self.mt5.account_info(), "account_info")

    def account_key(self) -> str:
        """รหัสย่อของ (Server, เลขบัญชี) ใช้เทียบเท่านั้น เลขบัญชีจริงไม่ถูกเขียนลงไฟล์"""
        a = self.account()
        return hashlib.sha256(f"{a.server}|{a.login}".encode()).hexdigest()[:16]

    def check_account(self) -> None:
        if self.locked and self.account_key() != self.locked:
            raise AccountChanged("บัญชีใน MT5 ไม่ใช่บัญชีที่บอทล็อกไว้ บอทจะไม่ทำอะไรจนกว่าจะสลับกลับ")

    def is_demo(self) -> bool:
        const = getattr(self.mt5, "ACCOUNT_TRADE_MODE_DEMO", None)
        return const is not None and self.account().trade_mode == const

    def trade_blockers(self) -> list[str]:
        t, a = self._need(self.mt5.terminal_info(), "terminal_info"), self.account()
        checks = ((t.connected, "terminal ไม่ได้ต่อ Server"), (t.trade_allowed, "ปุ่ม Algo Trading ปิดอยู่"),
                  (not t.tradeapi_disabled, "terminal ปิดการเทรดผ่าน API"), (a.trade_allowed, "บัญชีเทรดไม่ได้"),
                  (a.trade_expert, "บัญชีไม่อนุญาตให้โปรแกรมเทรด"))
        return [msg for ok, msg in checks if not ok]

    # ---------- ข้อมูล ----------
    def raw_rates(self, tf: str, count: int):
        return self._need(self.mt5.copy_rates_from_pos(self.symbol, getattr(self.mt5, f"TIMEFRAME_{tf}"), 0, count), f"copy_rates {tf}")

    def read_spec(self) -> ContractSpec:
        s = self._info()
        if min(s.trade_tick_size, s.trade_tick_value, s.volume_min, s.volume_step) <= 0:
            raise MT5Error("ค่าของสัญญาอ่านไม่ได้ (เป็น 0)")
        per_point = s.point / s.trade_tick_size * s.trade_tick_value if s.swap_mode == SWAP_MODE_POINTS else 0.0
        return ContractSpec(s.trade_tick_size, s.trade_tick_value_loss or s.trade_tick_value, s.volume_min, s.volume_max, s.volume_step,
                            s.trade_stops_level * s.point, s.digits, s.swap_long * per_point, s.swap_short * per_point,
                            (s.swap_rollover3days - 1) % 7)  # MT5: อาทิตย์ = 0

    def tick(self) -> Tick:
        k = self._need(self.mt5.symbol_info_tick(self.symbol), "symbol_info_tick")
        return Tick(Quote(to_ticks(k.bid, self.tick_size), to_ticks(k.ask, self.tick_size)), k.time_msc / 1000)

    def utc_offset(self) -> int | None:
        """offset ของเวลา Server จาก UTC (วินาที ปัดเป็น 30 นาที) · None = ตลาดปิด/tick เก่า วัดไม่ได้"""
        delta = self.tick().t - self.clock()
        off = round(delta / 1800) * 1800
        return off if abs(delta - off) < 60 else None

    # ---------- ตรวจคำสั่ง (ไม่ส่ง) ----------
    def comment(self, setup: int) -> str:
        return f"{self.cfg['run']['comment_prefix']}:S{setup}"[:MAX_COMMENT]

    def filling(self) -> int:
        mode = self._info().filling_mode
        if mode & FILLING_IOC_BIT:
            return self.mt5.ORDER_FILLING_IOC
        return self.mt5.ORDER_FILLING_FOK if mode & FILLING_FOK_BIT else self.mt5.ORDER_FILLING_RETURN

    def request(self, p: OrderPlan, digits: int) -> dict:
        """Market Order พร้อม SL และ TP ในคำสั่งเดียว (A.9)"""
        m, k = self.mt5, self.tick_size
        return {"action": m.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": p.lot,
                "type": m.ORDER_TYPE_BUY if p.dir > 0 else m.ORDER_TYPE_SELL, "price": round(p.entry * k, digits),
                "sl": round(p.sl * k, digits), "tp": round(p.tp * k, digits), "deviation": self.cfg["orders"]["deviation_points"],
                "magic": self.magic, "comment": self.comment(p.setup), "type_time": m.ORDER_TIME_GTC, "type_filling": self.filling()}

    def precheck(self, p: OrderPlan, spec: ContractSpec) -> list[str]:
        """เทียบเงินเสี่ยงกับ order_calc_profit แล้วตรวจคำสั่งด้วย order_check"""
        req = self.request(p, spec.digits)
        loss = self.mt5.order_calc_profit(req["type"], self.symbol, p.lot, req["price"], req["sl"])
        if loss is None:
            return [f"SYS:order_calc_profit ล้มเหลว {self.mt5.last_error()}"]
        if abs(-loss - p.risk_money) > p.risk_money * self.cfg["risk"]["tick_value_tolerance_pct"] / 100 + 0.01:
            return [f"SYS:เงินเสี่ยงไม่ตรง (คำนวณ {p.risk_money:.2f} โบรกเกอร์ {-loss:.2f})"]
        res = self.mt5.order_check(req)
        if res is None:
            return [f"SYS:order_check ล้มเหลว {self.mt5.last_error()}"]
        return [] if res.retcode == 0 else [f"SYS:order_check retcode {res.retcode} {res.comment}"]

    def positions(self) -> list:
        found = self._need(self.mt5.positions_get(symbol=self.symbol), "positions_get")
        self.check_account()  # หลังอ่าน: รายการว่างของบัญชีอื่นต้องไม่ถูกตีความว่า position ปิดแล้ว
        return [x for x in found if x.magic == self.magic]
