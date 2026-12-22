"""การส่งคำสั่งจริง — โหลดเฉพาะโหมด demo และเป็นไฟล์เดียวที่เรียก order_send

SL/TP ถูกตั้งในคำสั่งเปิดและไม่ถูกแก้อีก (P2) ยกเว้นทางออกฉุกเฉิน: position เปิดแล้วแต่ไม่มี SL"""
import time
from datetime import datetime, timedelta, timezone

from .mt5_adapter import MT5Client, MT5Error
from .risk import DAY, ContractSpec, Ledger, OrderPlan


class DemoOrders:
    def __init__(self, client: MT5Client, log, sleep=time.sleep):
        self.c, self.mt5, self.log, self.sleep = client, client.mt5, log, sleep
        self._require_demo()

    def _require_demo(self) -> None:
        if not self.c.is_demo():
            raise MT5Error("บัญชีที่ต่ออยู่ไม่ใช่บัญชี Demo (หรือยืนยันไม่ได้) → หยุด")

    def _send(self, req: dict):
        self._require_demo()
        self.c.check_account()
        res = self.mt5.order_send(req)
        self.log("order_send", request={k: v for k, v in req.items()}, retcode=getattr(res, "retcode", None),
                 price=getattr(res, "price", None), comment=getattr(res, "comment", None), error=None if res else str(self.mt5.last_error()))
        return res

    def open(self, p: OrderPlan, spec: ContractSpec) -> tuple[object | None, str]:
        """ส่งครั้งเดียว ไม่ retry · คืน (position, ปัญหา) ผลไม่ชัดเจน = ถาม positions_get ก่อนเสมอ"""
        if self.c.positions():
            return None, "P3:มี position ของบอทเปิดอยู่แล้ว"
        res = self._send(self.c.request(p, spec.digits))
        ok = res is not None and res.retcode == self.mt5.TRADE_RETCODE_DONE
        pos = self._find(attempts=5)
        if pos is None:
            return None, "SYS:ส่งสำเร็จแต่ไม่พบ position" if ok else f"SYS:order_send ไม่สำเร็จ {getattr(res, 'retcode', None)}"
        half = spec.tick_size / 2
        if abs(pos.sl - p.sl * spec.tick_size) < half and abs(pos.tp - p.tp * spec.tick_size) < half:
            return pos, ""
        if pos.sl == 0:  # ออเดอร์ไม่มี SL คำนวณความเสี่ยงไม่ได้ (A.1)
            self._send({"action": self.mt5.TRADE_ACTION_SLTP, "symbol": self.c.symbol, "position": pos.ticket,
                        "sl": round(p.sl * spec.tick_size, spec.digits), "tp": round(p.tp * spec.tick_size, spec.digits), "magic": self.c.magic})
            pos = self._find(attempts=3) or pos
            if pos.sl == 0:
                closed = self.close(pos)
                return (None if closed else pos), "SYS:ผิดแผน ตั้ง SL ไม่ได้ " + ("ปิด position แล้ว" if closed else "และปิดไม่สำเร็จ!")
        return pos, "SYS:SL/TP ของ position ไม่ตรงแผน"

    def _find(self, attempts: int):
        for n in range(attempts):
            found = self.c.positions()
            if found:
                return found[0]
            if n < attempts - 1:
                self.sleep(1)
        return None

    def close(self, pos) -> bool:
        """P5 (ก) หรือทางออกฉุกเฉิน · ก่อน retry ทุกครั้งตรวจว่ายังเปิดอยู่จริง"""
        o, m = self.c.cfg["orders"], self.mt5
        for _ in range(o["close_attempts"]):
            live = [x for x in self.c.positions() if x.ticket == pos.ticket]
            if not live:
                return True
            k = m.symbol_info_tick(self.c.symbol)
            buy = live[0].type == m.ORDER_TYPE_BUY
            self._send({"action": m.TRADE_ACTION_DEAL, "symbol": self.c.symbol, "position": pos.ticket, "volume": live[0].volume,
                        "type": m.ORDER_TYPE_SELL if buy else m.ORDER_TYPE_BUY, "price": k.bid if buy else k.ask, "deviation": o["deviation_points"],
                        "magic": self.c.magic, "comment": f"{self.c.cfg['run']['comment_prefix']}:P5", "type_time": m.ORDER_TIME_GTC, "type_filling": self.c.filling()})
            self.sleep(o["close_retry_seconds"])
        return not [x for x in self.c.positions() if x.ticket == pos.ticket]

    # ---------- สถานะจากโบรกเกอร์ ----------
    def _deals(self, a: int, b: int) -> list:
        dt = [datetime.fromtimestamp(x, timezone.utc) for x in (a, b)]
        return list(self.c._need(self.mt5.history_deals_get(dt[0], dt[1] + timedelta(days=1)), "history_deals_get"))

    @staticmethod
    def _net(d) -> float:
        return d.profit + d.commission + d.swap + d.fee

    def position_result(self, position_id: int) -> tuple[float, int, float, int] | None:
        """(ยอดสุทธิ, เวลาปิด, ราคาปิด, reason) ของ position ที่ปิดแล้ว"""
        deals = self.c._need(self.mt5.history_deals_get(position=position_id), "history_deals_get")
        outs = [d for d in deals if d.entry != self.mt5.DEAL_ENTRY_IN]
        if not outs:
            return None
        return sum(map(self._net, deals)), outs[-1].time, outs[-1].price, outs[-1].reason

    def ledger(self, now: int) -> Ledger:
        """สร้างสถานะของวันจากประวัติของโบรกเกอร์ทุกครั้ง (ไม่พึ่งไฟล์)

        ขาดทุน/จำนวน/แพ้ติดกัน นับเฉพาะ magic ของบอทนี้ เพราะมีบอทอื่นใช้บัญชีเดียวกัน"""
        day0 = now // DAY * DAY
        deals = self._deals(day0 - 7 * DAY, now)
        balance = self.c.account().balance
        self.c.check_account()
        led = Ledger(balance, now // DAY, balance - sum(self._net(d) for d in deals if d.time >= day0))
        mine = [d for d in deals if d.magic == self.c.magic and d.symbol == self.c.symbol]
        led.opened = sum(1 for d in mine if d.entry == self.mt5.DEAL_ENTRY_IN and d.time >= day0)
        ids = {d.position_id for d in mine} | {d.position_id for d in deals if d.entry != self.mt5.DEAL_ENTRY_IN and d.symbol == self.c.symbol}
        closed = []
        for pid in ids:  # deal ปิดด้วยมือมี magic = 0 จึงดูจาก deal เปิดของ position เดียวกัน
            full = self.c._need(self.mt5.history_deals_get(position=pid), "history_deals_get")
            if any(d.magic == self.c.magic and d.entry == self.mt5.DEAL_ENTRY_IN for d in full):
                res = self.position_result(pid)
                if res:
                    closed.append((res[1], res[0]))
        for t, net in sorted(closed):
            if net < 0:
                led.last_loss_t = t
            if t >= day0:
                led.closed_pnl += net
                led.streak = led.streak + 1 if net < 0 else 0
        return led
