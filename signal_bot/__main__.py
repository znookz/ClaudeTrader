"""python -m signal_bot                 ดูสัญญาณสดแบบ dry-run (แค่บันทึกว่าจะส่งอะไร)
python -m signal_bot --send-orders   ส่งออเดอร์เข้าบัญชี demo (ต้องมี approved_by_user = true ใน config)
python -m signal_bot --replay        ลองกฎกับแท่งย้อนหลัง
python -m signal_bot --report [demo|replay]"""
import argparse
import json
import time
import tomllib
from dataclasses import asdict

from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT
from tools.execution.broker import MT5Broker
from tools.execution.early_close import entries_blocked, must_be_flat

from .book import (DAY, Leg, append_leg, entry_block, free_number, minutes, replay, signal_price, summarize, target_of,
                   utc_minute)
from .engine import LONG, WARMUP, Bar, Signal, signals
from .exits import at_risk, check, protection, stage_at

CONFIG = REPO_ROOT / "config" / "signal_bot.toml"
FILES = {"demo": "trades.csv", "replay": "replay_trades.csv"}


def rates(mt5, cfg: dict, count: int, point: float) -> list[Bar]:
    """แท่งสุดท้ายคือแท่งที่ยังไม่ปิด"""
    tf = getattr(mt5, f"TIMEFRAME_{cfg['run']['timeframe']}")
    data = mt5.copy_rates_from_pos(cfg["run"]["symbol"], tf, 0, count)
    if data is None or not len(data):
        raise RuntimeError(f"อ่านแท่งไม่ได้: {mt5.last_error()}")
    return [Bar(t, o, h, lo, c, v, s * point) for t, o, h, lo, c, v, s, _ in data.tolist()]


class Live:
    def __init__(self, cfg: dict, mt5, send: bool, clock=time.time, folder=None):
        check(cfg)
        self.cfg, self.mt5, self.send, self.clock = cfg, mt5, send, clock  # Server ของ Exness เป็น UTC (config/market.toml)
        run = cfg["run"]
        self.symbol, self.magic = run["symbol"], run["magic"]
        self.dir = folder or REPO_ROOT / cfg["files"]["runtime_dir"]
        self.dir.mkdir(parents=True, exist_ok=True)
        self.info = mt5.symbol_info(self.symbol)
        self.broker = MT5Broker(mt5, "UTC", cfg["orders"]["filling_modes"])
        self.account = self._account_id()
        self.state_path = self.dir / "state.json"
        state = json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path.exists() else {}
        self.legs = [Leg(**x) for x in state.get("legs", [])]
        self.halted_day = state.get("halted_day")
        self.last_signal = state.get("last_signal", 0)
        self.last_bar = 0

    def log(self, event: str, **data) -> None:
        row = {"at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(self.clock())), "event": event, "send": self.send, **data}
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
        return (a.server, a.login)

    def _save(self) -> None:
        self.state_path.write_text(json.dumps({"legs": [asdict(x) for x in self.legs], "halted_day": self.halted_day,
                                               "last_signal": self.last_signal}), encoding="utf-8")

    def positions(self) -> list:
        """ไม้ของบอทนี้ · อ่านไม่ได้ = error (ห้ามเข้าใจว่าไม่มีไม้)"""
        if self.mt5.positions_get(symbol=self.symbol) is None:
            raise RuntimeError(f"อ่านไม้ที่เปิดอยู่ไม่ได้: {self.mt5.last_error()}")
        return self.broker.open_positions(self.symbol, self.magic)

    def day_numbers(self) -> tuple[float, float]:
        """(ยอดต้นวัน, กำไร/ขาดทุนวันนี้ของบอทนี้ รวมที่ยังลอย) อ่านจากโบรกเกอร์ทุกครั้ง"""
        day0 = int(self.clock()) // DAY * DAY
        deals = self.mt5.history_deals_get(day0, day0 + 2 * DAY)
        found = self.mt5.positions_get(symbol=self.symbol)
        if deals is None or found is None:
            raise RuntimeError(f"อ่านประวัติไม่ได้: {self.mt5.last_error()}")

        def net(d):
            return d.profit + d.commission + d.swap + d.fee

        day_start = self.mt5.account_info().balance - sum(net(d) for d in deals)
        pnl = sum(p.profit + p.swap for p in found if p.magic == self.magic)
        for pid in {d.position_id for d in deals if d.symbol == self.symbol}:
            whole = self.mt5.history_deals_get(position=pid) or ()
            if any(d.magic == self.magic and d.entry == self.mt5.DEAL_ENTRY_IN for d in whole):
                pnl += sum(net(d) for d in whole if d.time >= day0)
        return day_start, pnl

    def manage(self) -> None:
        """บันทึกไม้ที่ปิดแล้ว, ปิดตอน flat / ข้ามวัน / ถึงเพดานขาดทุน, ดูแลไม้ที่ถึง TP2"""
        positions = self.positions()
        live_ids = {p.id for p in positions}
        for leg in [x for x in self.legs if x.position_id not in live_ids]:
            d = self.broker.closed_deal_summary(leg.position_id)
            if d is None:
                continue
            pnl = d.profit + d.swap + d.commission
            reason = {"stop": "sl_moved" if leg.stage else "sl", "target": "tp"}.get(d.exit_reason, leg.why or "closed")
            append_leg(self.dir / FILES["demo"], leg, d.exit_time.timestamp(), d.exit_price, reason, pnl)
            self.legs.remove(leg)
            self._save()
            self.log("closed", leg=leg.leg, position=leg.position_id, pnl=round(pnl, 2), reason=reason)
        if not positions:
            return
        now = self.clock()
        day = int(now) // DAY
        day_start, pnl = self.day_numbers()
        if -pnl >= day_start * self.cfg["risk"]["daily_loss_limit_pct"] / 100 and self.halted_day != day:
            self.halted_day = day
            self._save()
            self.log("daily_limit", day_start=round(day_start, 2), pnl=round(pnl, 2))
        flat = utc_minute(now) >= minutes(self.cfg["risk"]["flat_utc"]) or must_be_flat(now)
        legs = {x.position_id: x for x in self.legs}
        for p in positions:
            if flat or self.halted_day == day or int(p.open_time.timestamp()) // DAY < day:
                res = self.broker.close_position(p, self.cfg["orders"]["deviation_points"])
                self.log("close", position=p.id, ok=res.ok, message=res.message)
            elif p.id in legs:
                self.protect(legs[p.id], p)

    def protect(self, leg: Leg, p) -> None:
        """กฎใน exits.py · ส่งไม่สำเร็จ = ลองใหม่รอบหน้า (เทียบกับ SL จริงที่โบรกเกอร์ทุกครั้ง)"""
        q = self.broker.quote(self.symbol)
        price = q.bid if leg.side == LONG else q.ask
        stage = stage_at(self.cfg, leg, price)
        if stage > leg.stage:
            leg.stage = stage
            self._save()
        stop, back = protection(self.cfg, leg)
        if back is None:
            return
        if leg.side * (price - back) <= 0:
            res = self.broker.close_position(p, self.cfg["orders"]["deviation_points"])
            self.log("close", position=p.id, ok=res.ok, message=res.message, why=f"back_tp{leg.stage}", number=leg.number)
            if res.ok:
                leg.why = f"back_tp{leg.stage}"
                self._save()
            return
        stop = round(stop, self.info.digits)
        if not p.stop_price or leg.side * (stop - p.stop_price) > self.info.point / 2:  # SL เลื่อนไปทางกำไรเท่านั้น
            res = self.broker.move_stop(p, stop)
            self.log("move_sl", position=p.id, ok=res.ok, message=res.message, stage=leg.stage, number=leg.number, sl=stop)

    def new_signal(self) -> Signal | None:
        """สัญญาณที่เพิ่งเกิดตอนแท่งล่าสุดปิด (None = ไม่มีแท่งใหม่หรือไม่มีสัญญาณ)"""
        now_bar = rates(self.mt5, self.cfg, 1, self.info.point)[-1].t
        if now_bar == self.last_bar:
            return None
        bars = rates(self.mt5, self.cfg, self.cfg["signal"]["history_bars"] + WARMUP, self.info.point)
        self.last_bar = bars[-1].t
        found = signals(bars, self.cfg["signal"], self.cfg["orders"], every=True)
        return found[-1] if found and found[-1].opened == bars[-1].t else None

    def enter(self, sig: Signal) -> None:
        now, o = self.clock(), self.cfg["orders"]
        sig.number = free_number(self.cfg, self.legs)  # ช่องว่าง = ไม่มีไม้ของบอท ไม่ใช่สัญญาณเก่าบนกราฟ
        name, tp = target_of(self.cfg, sig)
        plan = {"number": sig.number, "side": "BUY" if sig.side == LONG else "SELL", "entry": round(sig.entry, 3), "sl": round(sig.sl, 3),
                "leg": name, "tp": round(tp, 3)}
        if sig.opened <= self.last_signal:
            return  # เข้าไปแล้วก่อนรีสตาร์ท
        self.last_signal = sig.opened
        self._save()  # บันทึกก่อนส่ง: ล้มกลางทางก็ไม่ส่งซ้ำ
        q = self.broker.quote(self.symbol)
        day_start, pnl = self.day_numbers()
        held, legs = self.positions(), {x.position_id: x for x in self.legs}
        why = ("late" if now - sig.opened > self.cfg["run"]["max_entry_delay_seconds"]
               else "stop_file" if (self.dir / self.cfg["files"]["stop_file"]).exists()
               else "halted" if self.halted_day == int(now) // DAY
               else "early_close" if entries_blocked(now)
               else entry_block(self.cfg, now, sig, q.bid, q.ask,
                                [at_risk(p.side, p.open_price, p.stop_price) for p in held],
                                [(p.side, signal_price(self.cfg, legs[p.id]) if p.id in legs else p.open_price) for p in held],
                                day_start, pnl, self.info.trade_contract_size,
                                # ไม้ที่ไม่มีใน state.json: SL ที่ทุนหรือดีกว่า = ถือว่าถึง TP2 แล้ว
                                [p.side for p in held if not (legs[p.id].stage >= 1 if p.id in legs
                                                              else at_risk(p.side, p.open_price, p.stop_price) == 0)]))
        if why:
            self.log("skip", why=why, **plan)
            return
        if not self.send:
            self.log("would_order", bid=q.bid, ask=q.ask, **plan)
            return
        if self._account_id() != self.account:
            raise SystemExit("บัญชีใน MT5 เปลี่ยน → หยุด")
        comment = f"{self.cfg['run']['comment_prefix']}:{sig.number}:{name}"
        res = self.broker.market_order(self.symbol, sig.side, o["lot"], sig.sl, comment, self.magic, o["deviation_points"], tp)
        # เลขไม้ = เลขออเดอร์ที่เปิด (บัญชี hedging) · res.position_id เดาจากเวลาเปิด จึงไม่ใช้
        self.log("order", ok=res.ok, message=res.message, position=res.order_id, fill=res.fill_price, **plan)
        if res.ok and res.order_id:
            self.legs.append(Leg(sig.signal_t, now, sig.side, name, res.fill_price or sig.entry, sig.sl, tp, sig.number, res.order_id))
            self._save()

    def step(self) -> None:
        if self._account_id() != self.account:
            raise SystemExit("บัญชีใน MT5 เปลี่ยน → หยุด")
        if self.send:
            self.manage()
        sig = self.new_signal()
        if sig:
            self.enter(sig)

    def run(self) -> None:
        self.new_signal()  # สัญญาณที่เกิดก่อนเปิดบอท = ไม่เข้า รอตัวถัดไป
        self.log("start", symbol=self.symbol, timeframe=self.cfg["run"]["timeframe"], lot=self.cfg["orders"]["lot"],
                 tp=self.cfg["orders"]["targets"][self.cfg["orders"]["target"] - 1], sl=self.cfg["orders"]["sl"],
                 max_open=self.cfg["signal"]["max_open"],
                 opposite_between_tp=self.cfg["signal"]["opposite_between_tp"],
                 same_side_after_tp2=self.cfg["signal"]["same_side_after_tp2"], exits=self.cfg["exits"],
                 daily_loss_limit_pct=self.cfg["risk"]["daily_loss_limit_pct"])
        while True:
            try:
                self.step()
            except Exception as e:  # บอทต้องไม่ล้ม: ถ้าล้ม ไม้ที่เปิดอยู่จะไม่ถูกปิดตอน flat
                self.log("error", message=f"{type(e).__name__}: {e}")
                if self.mt5.account_info() is None:
                    self.mt5.initialize()
            time.sleep(self.cfg["run"]["poll_seconds"])


def main() -> None:
    use_utf8_output()
    ap = argparse.ArgumentParser(prog="signal_bot")
    ap.add_argument("--send-orders", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--report", nargs="?", const="demo", choices=FILES)
    args = ap.parse_args()
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    check(cfg)
    folder = REPO_ROOT / cfg["files"]["runtime_dir"]
    if args.report:
        print(summarize(folder / FILES[args.report]))
        return
    if args.send_orders and cfg["risk"]["approved_by_user"] is not True:
        raise SystemExit("ยังไม่ได้รับอนุมัติให้ส่งออเดอร์: ผู้ใช้ต้องตั้ง approved_by_user = true ใน config/signal_bot.toml")

    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise SystemExit(f"ต่อ MT5 ไม่ได้: {mt5.last_error()}")
    try:
        if args.replay:
            info = mt5.symbol_info(cfg["run"]["symbol"])
            bars = rates(mt5, cfg, cfg["replay"]["bars"], info.point)
            found = signals(bars, cfg["signal"], cfg["orders"], every=True)
            balance = mt5.account_info().balance
            done, blocked = replay(bars, found, cfg, balance, info.trade_contract_size)
            worst, _ = replay(bars, found, cfg, balance, info.trade_contract_size, worst_case=True)
            out = folder / FILES["replay"]
            out.unlink(missing_ok=True)
            for row in done:
                append_leg(out, *row)
            print(summarize(out))
            print(f"\nกรณีแย่สุดของกฎ [exits]: เฉลี่ย {sum(x[4] for x in worst) / max(len(worst), 1):+.2f} USD ต่อไม้ ({len(worst)} ไม้)")
            print(f"\nสัญญาณทั้งหมด {len(found)} · ไม่ได้เข้า: {blocked}")
        else:
            Live(cfg, mt5, args.send_orders).run()
    except KeyboardInterrupt:
        pass
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
