"""วงรันสด: ชุดไม้เดียว อ่านสถานะจริงจากโบรกเกอร์ทุกรอบ (dry-run ใช้ออเดอร์เสมือนในหน่วยความจำ)"""
import json
import time
from dataclasses import asdict
from datetime import datetime, timezone

from tools.execution.broker import MT5Broker, OrderResult, Position

from .core import LONG, Plan, add_price, can_open, direction, load_rules, make_plan, next_deficit, stop_price

DAY = 86400


class PaperBroker:
    """ออเดอร์เสมือนสำหรับ dry-run: ราคาจาก tick จริง ไม่คิด swap/slippage"""

    def __init__(self, quote, contract: float):
        self.quote, self.contract = quote, contract
        self.positions: list[Position] = []
        self.closed: dict[int, float] = {}
        self.next_id = 0

    def open_positions(self, symbol, magic):
        q = self.quote(symbol)
        for p in list(self.positions):  # SL ฝั่งโบรกเกอร์
            price = q.bid if p.side == LONG else q.ask
            if (p.stop_price - price) * p.side >= 0:
                self._close(p, price)
        return list(self.positions)

    def market_order(self, symbol, side, lots, stop, comment, magic, deviation, tp_price=None):
        q = self.quote(symbol)
        price = q.ask if side == LONG else q.bid
        self.next_id += 1
        self.positions.append(Position(self.next_id, symbol, side, lots, price, stop, None))
        return OrderResult(True, "paper", self.next_id, price)

    def _close(self, p: Position, price: float) -> None:
        self.closed[p.id] = (price - p.open_price) * p.side * p.lots * self.contract
        self.positions.remove(p)

    def close_position(self, p, deviation):
        q = self.quote(p.symbol)
        self._close(p, q.bid if p.side == LONG else q.ask)
        return OrderResult(True, "paper")

    def pnl(self, positions) -> float:
        q = self.quote(positions[0].symbol)
        return sum((((q.bid if p.side == LONG else q.ask) - p.open_price) * p.side * p.lots * self.contract)
                   for p in positions)

    def result(self, position_id):
        return self.closed.get(position_id)


class DemoBroker(MT5Broker):
    def __init__(self, mt5, filling_modes):
        super().__init__(mt5, "UTC", filling_modes)  # Server ของ Exness เป็น UTC (config/market.toml)

    def pnl(self, positions) -> float:
        ids = {p.id for p in positions}
        found = self.mt5.positions_get(symbol=positions[0].symbol)
        if found is None:
            raise RuntimeError(f"positions_get ไม่ได้: {self.mt5.last_error()}")
        return sum(p.profit + p.swap for p in found if p.identifier in ids)

    def result(self, position_id):
        d = self.closed_deal_summary(position_id)
        return None if d is None else d.profit + d.swap + d.commission

    def open_positions(self, symbol, magic):
        # positions_get คืน None = อ่านไม่ได้ ไม่ใช่ "ไม่มีไม้"
        if self.mt5.positions_get(symbol=symbol) is None:
            raise RuntimeError(f"positions_get ไม่ได้: {self.mt5.last_error()}")
        return super().open_positions(symbol, magic)


class Live:
    def __init__(self, cfg: dict, mt5, send: bool, folder, broker=None, clock=time.time):
        self.cfg, self.mt5, self.send, self.clock = cfg, mt5, send, clock
        run = cfg["run"]
        self.symbol, self.magic = run["symbol"], run["magic"]
        self.rules = load_rules(cfg, run["variant"])
        self.dir = folder
        self.dir.mkdir(parents=True, exist_ok=True)
        self.account = self._account_id()
        info = mt5.symbol_info(self.symbol)
        real = DemoBroker(mt5, run["filling_modes"])
        self.broker = broker or (real if send else PaperBroker(real.quote, info.trade_contract_size))
        self.state_path = self.dir / ("state_demo.json" if send else "state_dry_run.json")
        state = {"basket": None, "deficit": 0.0, "day": 0, "realized": 0.0}
        if send and self.state_path.exists():
            state.update(json.loads(self.state_path.read_text(encoding="utf-8")))
        self.state = state
        self.retry_at = 0.0

    def log(self, event: str, **data) -> None:
        row = {"at": datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
               "event": event, "send": self.send, **data}
        line = json.dumps(row, ensure_ascii=False, default=str)
        with open(self.dir / "log.jsonl", "a", encoding="utf-8") as f:
            f.write(line + "\n")
        print(line, flush=True)

    def _account_id(self):
        a = self.mt5.account_info()
        if a is None:
            raise RuntimeError(f"อ่านบัญชีไม่ได้: {self.mt5.last_error()}")
        if a.trade_mode != self.mt5.ACCOUNT_TRADE_MODE_DEMO:
            raise SystemExit("บัญชีนี้ไม่ใช่ demo → หยุด")
        if a.margin_mode != self.mt5.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING:
            raise SystemExit("บอทนี้ต้องใช้บัญชีแบบ hedging → หยุด")
        return (a.server, a.login)

    def _save(self) -> None:
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")

    def _order(self, plan: Plan, level: int, stop: float):
        lot = plan.lots[level]
        res = self.broker.market_order(self.symbol, plan.side, lot, stop,
                                       f"{self.cfg['run']['comment_prefix']}:{level + 1}", self.magic,
                                       self.cfg["run"]["deviation_points"])
        self.log("order", ok=res.ok, message=res.message, side=plan.side, lot=lot, level=level + 1,
                 price=res.fill_price, sl=round(stop, 3))
        if not res.ok:
            self.retry_at = self.clock() + 60
        return res

    def _settle(self) -> None:
        """ชุดไม้ปิดหมดแล้ว (บอทปิดเอง หรือ SL ที่โบรกเกอร์) → บันทึกผล"""
        basket = self.state["basket"]
        results = [self.broker.result(i) for i in basket["ids"]]
        if any(r is None for r in results):
            return  # ประวัติยังไม่มา รอรอบหน้า
        pnl = sum(results)
        self.state["realized"] += pnl
        self.state["deficit"] = next_deficit(self.state["deficit"], pnl)
        self.state["basket"] = None
        self._save()
        self.log("basket_closed", pnl=round(pnl, 2), levels=len(basket["ids"]), today=round(self.state["realized"], 2),
                 deficit=round(self.state["deficit"], 2))

    def step(self, h1_closes) -> None:
        now = self.clock()
        day = int(now) // DAY
        if day != self.state["day"]:
            self.state.update(day=day, realized=0.0)
            self._save()
        positions = self.broker.open_positions(self.symbol, self.magic)
        basket = self.state["basket"]
        if positions and basket is None:
            if now >= self.retry_at:  # ไฟล์สถานะหาย: ไม่เดาแผนเดิม ไม้ยังมี SL ที่โบรกเกอร์
                self.retry_at = now + 300
                self.log("unknown_positions", count=len(positions))
            return
        if basket and not positions:
            self._settle()
            return
        if basket:
            self._manage(basket, positions, now)
            return
        if now < self.retry_at or (self.dir / self.cfg["files"]["stop_file"]).exists():
            return
        q = self.broker.quote(self.symbol)
        t = datetime.fromtimestamp(now, timezone.utc)
        if not can_open(self.rules, t.weekday(), t.hour * 60 + t.minute, q.ask - q.bid, self.state["realized"]):
            return
        side = direction(h1_closes(), self.rules["ema_period"])
        if not side:
            return
        plan = make_plan(self.rules, side, self.state["deficit"])
        price = q.ask if side == LONG else q.bid
        res = self._order(plan, 0, stop_price(plan, price))
        if res.ok:
            # บัญชี hedging: เลข position = ticket ของออเดอร์เปิด (ได้ทันทีแม้ positions_get ยังไม่อัปเดต)
            ids = [res.order_id or res.position_id]
            self.state["basket"] = {"plan": asdict(plan), "first": res.fill_price or price, "ids": ids, "closing": False}
            self._save()

    def _manage(self, basket: dict, positions, now: float) -> None:
        plan = Plan(**basket["plan"])
        new = [p.id for p in positions if p.id not in basket["ids"]]
        if new:
            basket["ids"] += new
            self._save()
        if basket["closing"] or self.broker.pnl(positions) >= plan.target_usd:
            basket["closing"] = True
            self._save()
            for p in positions:
                res = self.broker.close_position(p, self.cfg["run"]["deviation_points"])
                self.log("close", position=p.id, ok=res.ok, message=res.message)
            return
        level = len(basket["ids"])  # นับจากไม้ที่เคยเปิด ไม่เปิดชั้นเดิมซ้ำถ้ามีไม้ถูกปิดด้วยมือ
        trigger = add_price(plan, basket["first"], level)
        if trigger is None or now < self.retry_at:
            return
        q = self.broker.quote(self.symbol)
        price = q.ask if plan.side == LONG else q.bid
        stop = stop_price(plan, basket["first"])
        if (trigger - price) * plan.side >= 0 and (price - stop) * plan.side > 0:
            res = self._order(plan, level, stop)
            opened = res.order_id or res.position_id
            if res.ok and opened not in basket["ids"]:
                basket["ids"].append(opened)
                self._save()

    def _h1_closes(self) -> list[float]:
        data = self.mt5.copy_rates_from_pos(self.symbol, self.mt5.TIMEFRAME_H1, 1, self.rules["ema_period"] * 6)
        if data is None or not len(data):
            raise RuntimeError(f"อ่านแท่ง H1 ไม่ได้: {self.mt5.last_error()}")
        return [float(x["close"]) for x in data]

    def run(self) -> None:
        self.log("start", symbol=self.symbol, variant=self.cfg["run"]["variant"], lots=self.rules["lots"],
                 step_usd=self.rules["step_usd"], daily_goal_usd=self.rules["daily_goal_usd"])
        while True:
            try:
                if self._account_id() != self.account:
                    raise SystemExit("บัญชีใน MT5 เปลี่ยน → หยุด")
                self.step(self._h1_closes)
            except RuntimeError as e:
                self.log("error", message=str(e))
                if self.mt5.account_info() is None:
                    self.mt5.initialize()
            time.sleep(self.cfg["run"]["poll_seconds"])
