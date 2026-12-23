"""วงรันสด: ไม้เดียว อ่านสถานะจริงจากโบรกเกอร์ทุกรอบ (dry-run ใช้ออเดอร์เสมือนในหน่วยความจำ)"""
import json
import time
from datetime import datetime, timezone

import pandas as pd

from tools.execution.broker import MT5Broker, OrderResult, Position

from .core import LONG, allowed, can_open, minutes, next_deficit, plan, signals

DAY = 86400


class PaperBroker:
    """ออเดอร์เสมือนสำหรับ dry-run: ราคาจาก tick จริง ไม่คิด swap/slippage"""

    def __init__(self, quote, contract: float):
        self.quote, self.contract = quote, contract
        self.positions: list[Position] = []
        self.closed: dict[int, float] = {}
        self.targets: dict[int, float] = {}
        self.next_id = 0

    def open_positions(self, symbol, magic):
        q = self.quote(symbol)
        for p in list(self.positions):  # SL/TP ฝั่งโบรกเกอร์
            price = q.bid if p.side == LONG else q.ask
            if (p.stop_price - price) * p.side >= 0 or (price - self.targets[p.id]) * p.side >= 0:
                self._close(p, price)
        return list(self.positions)

    def market_order(self, symbol, side, lots, stop, comment, magic, deviation, tp_price=None):
        q = self.quote(symbol)
        price = q.ask if side == LONG else q.bid
        self.next_id += 1
        self.positions.append(Position(self.next_id, symbol, side, lots, price, stop, None))
        self.targets[self.next_id] = tp_price
        return OrderResult(True, "paper", self.next_id, price)

    def _close(self, p: Position, price: float) -> None:
        self.closed[p.id] = (price - p.open_price) * p.side * p.lots * self.contract
        self.positions.remove(p)

    def close_position(self, p, deviation):
        q = self.quote(p.symbol)
        self._close(p, q.bid if p.side == LONG else q.ask)
        return OrderResult(True, "paper")

    def result(self, position_id):
        return self.closed.get(position_id)


class DemoBroker(MT5Broker):
    def __init__(self, mt5, filling_modes):
        super().__init__(mt5, "UTC", filling_modes)  # Server ของ Exness เป็น UTC (config/market.toml)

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
        self.symbol, self.magic, self.method = run["symbol"], run["magic"], run["method"]
        self.rules = cfg["rules"]
        self.dir = folder
        self.dir.mkdir(parents=True, exist_ok=True)
        self.account = self._account_id()
        self.contract = mt5.symbol_info(self.symbol).trade_contract_size
        real = DemoBroker(mt5, run["filling_modes"])
        self.broker = broker or (real if send else PaperBroker(real.quote, self.contract))
        self.state_path = self.dir / ("state_demo.json" if send else "state_dry_run.json")
        state = {"trade": None, "deficit": 0.0, "day": 0, "realized": 0.0, "trades": 0, "bar": ""}
        if send and self.state_path.exists():
            saved = json.loads(self.state_path.read_text(encoding="utf-8"))
            state.update({k: v for k, v in saved.items() if k in state})
        self.state = state
        self.warned_at = 0.0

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

    def step(self, m15_bars) -> None:
        now = self.clock()
        day = int(now) // DAY
        if day != self.state["day"]:
            self.state.update(day=day, realized=0.0, trades=0)
            self._save()
        positions = self.broker.open_positions(self.symbol, self.magic)
        trade = self.state["trade"]
        if trade:
            if positions:
                self._flat(trade, positions, now)
            else:
                self._settle(trade)
            return
        if positions:  # ไฟล์สถานะหาย: ไม้ยังมี SL/TP ที่โบรกเกอร์ ไม่เปิดเพิ่ม
            if now - self.warned_at >= 300:
                self.warned_at = now
                self.log("unknown_positions", count=len(positions))
            return
        if (self.dir / self.cfg["files"]["stop_file"]).exists():
            return
        self._enter(m15_bars(), now)

    def _flat(self, trade: dict, positions, now: float) -> None:
        flat = int(now % DAY) // 60 >= minutes(self.rules["flat_utc"])
        if not flat and trade["day"] == int(now) // DAY:
            return
        for p in positions:
            res = self.broker.close_position(p, self.cfg["run"]["deviation_points"])
            self.log("close", position=p.id, ok=res.ok, message=res.message)

    def _settle(self, trade: dict) -> None:
        """ไม้ปิดแล้ว (SL/TP ที่โบรกเกอร์ หรือบอทปิดตอน flat) → บันทึกผลและยอดที่ต้องเก็บคืน"""
        pnl = self.broker.result(trade["id"])
        if pnl is None:
            return  # ประวัติยังไม่มา รอรอบหน้า
        self.state["realized"] += pnl
        self.state["deficit"] = next_deficit(self.state["deficit"], pnl)
        self.state["trade"] = None
        self._save()
        self.log("closed", pnl=round(pnl, 2), today=round(self.state["realized"], 2),
                 deficit=round(self.state["deficit"], 2))

    def _enter(self, bars: pd.DataFrame, now: float) -> None:
        stamp = str(bars["time"].iloc[-1])
        if stamp == self.state["bar"]:
            return
        self.state["bar"] = stamp
        self._save()
        sig = signals(bars, self.rules).iloc[-1]
        side = int(sig["side"])
        closed_at = bars["time"].iloc[-1].timestamp() + 900
        if not side or now - closed_at > self.cfg["run"]["max_entry_delay_seconds"]:
            return
        q = self.broker.quote(self.symbol)
        t = datetime.fromtimestamp(now, timezone.utc)
        if not can_open(self.rules, t.weekday(), t.hour * 60 + t.minute, q.ask - q.bid, self.state["realized"],
                        self.state["trades"]):
            return
        if not allowed(self.method, self.state["deficit"], side, int(sig["h4"])):
            self.log("skip", why="h4_disagrees", side=side)
            return
        lot, sl_dist, tp_dist = plan(self.rules, self.method, self.state["deficit"], float(sig["atr"]), self.contract)
        price = q.ask if side == LONG else q.bid
        sl, tp = price - side * sl_dist, price + side * tp_dist
        res = self.broker.market_order(self.symbol, side, lot, sl, f"{self.cfg['run']['comment_prefix']}:{self.method}",
                                       self.magic, self.cfg["run"]["deviation_points"], tp)
        self.log("order", ok=res.ok, message=res.message, side=side, lot=lot, price=res.fill_price,
                 sl=round(sl, 3), tp=round(tp, 3), deficit=round(self.state["deficit"], 2))
        if res.ok:
            # บัญชี hedging: เลข position = ticket ของออเดอร์เปิด
            self.state["trade"] = {"id": res.order_id or res.position_id, "day": int(now) // DAY}
            self.state["trades"] += 1
            self._save()

    def _bars(self) -> pd.DataFrame:
        data = self.mt5.copy_rates_from_pos(self.symbol, self.mt5.TIMEFRAME_M15, 1, 6000)
        if data is None or not len(data):
            raise RuntimeError(f"อ่านแท่ง M15 ไม่ได้: {self.mt5.last_error()}")
        bars = pd.DataFrame(data)
        bars["time"] = pd.to_datetime(bars["time"], unit="s", utc=True)
        return bars

    def run(self) -> None:
        self.log("start", symbol=self.symbol, method=self.method, deficit=round(self.state["deficit"], 2),
                 daily_goal_usd=self.rules["daily_goal_usd"], max_lot=self.rules["max_lot"])
        while True:
            try:
                if self._account_id() != self.account:
                    raise SystemExit("บัญชีใน MT5 เปลี่ยน → หยุด")
                self.step(self._bars)
            except RuntimeError as e:
                self.log("error", message=str(e))
                if self.mt5.account_info() is None:
                    self.mt5.initialize()
            time.sleep(self.cfg["run"]["poll_seconds"])
