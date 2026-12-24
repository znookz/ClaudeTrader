"""python -m lab_bot                 รันสดแบบ dry-run (ออเดอร์เสมือน ไม่ส่งอะไร)
python -m lab_bot --send-orders   ส่งออเดอร์เข้าบัญชี demo
python -m lab_bot --replay        ลองกฎกับ M1 ย้อนหลัง
python -m lab_bot --report [demo|dry|replay]"""
import argparse
import json
import time
import tomllib
from dataclasses import asdict

from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT
from tools.execution.broker import MT5Broker
from tools.execution.early_close import entries_blocked, must_be_flat

from .book import PaperBook, Trade, append_trade, entry_block, limit_hit, minutes, stop_and_target, utc_minute
from .engine import DAY, H1, LONG, M1, M15, Bar, Engine
from .report import summarize

CONFIG = REPO_ROOT / "config" / "lab_bot.toml"
FILES = {"demo": "trades.csv", "dry": "dry_trades.csv", "replay": "replay_trades.csv"}
SECONDS = {"M1": M1, "M15": M15, "H1": H1}


def rates(mt5, symbol: str, tf: str, count: int, point: float) -> list[Bar]:
    """แท่งที่ปิดแล้วเท่านั้น (เริ่มจากตำแหน่ง 1)"""
    data = mt5.copy_rates_from_pos(symbol, getattr(mt5, f"TIMEFRAME_{tf}"), 1, count)
    if data is None or not len(data):
        raise RuntimeError(f"อ่านแท่ง {tf} ไม่ได้: {mt5.last_error()}")
    return [Bar(int(x["time"]), float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]),
                float(x["spread"]) * point) for x in data]


class Feeder:
    """ป้อนแท่งเข้า Engine ตามเวลาปิด: H1/M15 ที่ปิดไม่ช้ากว่าแท่ง M1 นั้นเข้าก่อน"""

    def __init__(self, engine: Engine):
        self.engine = engine
        self.last = {"M1": 0, "M15": 0, "H1": 0}

    def feed(self, m1: list[Bar], m15: list[Bar], h1: list[Bar]):
        queues = {tf: [b for b in bars if b.t > self.last[tf]] for tf, bars in (("H1", h1), ("M15", m15))}
        idx = {"H1": 0, "M15": 0}
        for bar in m1:
            if bar.t <= self.last["M1"]:
                continue
            for tf, add in (("H1", self.engine.add_h1), ("M15", self.engine.add_m15)):
                q = queues[tf]
                while idx[tf] < len(q) and q[idx[tf]].t + SECONDS[tf] <= bar.t + M1:
                    add(q[idx[tf]])
                    self.last[tf] = q[idx[tf]].t
                    idx[tf] += 1
            self.last["M1"] = bar.t
            yield bar, self.engine.add_m1(bar)


def replay(cfg: dict, mt5, info, balance: float) -> None:
    sym, n = cfg["run"]["symbol"], cfg["replay"]["bars_m1"]
    m1 = rates(mt5, sym, "M1", n, info.point)
    m15 = rates(mt5, sym, "M15", n // 15 + 500, info.point)
    h1 = rates(mt5, sym, "H1", n // 60 + 1500, info.point)
    out = REPO_ROOT / cfg["files"]["runtime_dir"] / FILES["replay"]
    out.unlink(missing_ok=True)
    book = PaperBook(cfg, balance, info.trade_contract_size, out)
    for bar, sig in Feeder(Engine(cfg)).feed(m1, m15, h1):
        book.on_bar(bar)
        book.pending = sig
    print(summarize(out))
    print(f"\nสัญญาณที่ไม่ได้เข้า: {book.blocked}")


class Live:
    def __init__(self, cfg: dict, mt5, send: bool):
        self.cfg, self.mt5, self.send = cfg, mt5, send
        run = cfg["run"]
        self.symbol, self.magic = run["symbol"], run["magic"]
        self.dir = REPO_ROOT / cfg["files"]["runtime_dir"]
        self.dir.mkdir(parents=True, exist_ok=True)
        self.info = mt5.symbol_info(self.symbol)
        self.broker = MT5Broker(mt5, "UTC", cfg["orders"]["filling_modes"])
        self.account = self._account_id()
        self.state_path = self.dir / "state.json"
        state = json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path.exists() else {}
        self.open = [Trade(**t) for t in state.get("open", [])]
        self.halted_day = state.get("halted_day")
        self.last_entry_t = state.get("last_entry_t", 0)
        self.book = None if send else PaperBook(cfg, mt5.account_info().balance, self.info.trade_contract_size,
                                                self.dir / FILES["dry"])

    def log(self, event: str, **data) -> None:
        row = {"at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), "event": event, "send": self.send, **data}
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
        self.state_path.write_text(json.dumps({"open": [asdict(t) for t in self.open], "halted_day": self.halted_day,
                                               "last_entry_t": self.last_entry_t}), encoding="utf-8")

    def _server_now(self) -> float:
        return time.time()  # Server ของ Exness เป็น UTC (config/market.toml)

    def day_numbers(self) -> tuple[float, float]:
        """(ยอดต้นวัน, กำไร/ขาดทุนวันนี้ของบอทนี้ รวมที่ยังลอย) อ่านจากโบรกเกอร์ทุกครั้ง"""
        day0 = int(self._server_now()) // DAY * DAY
        deals = self.mt5.history_deals_get(day0, day0 + 2 * DAY)
        found = self.mt5.positions_get(symbol=self.symbol)
        if deals is None or found is None:
            raise RuntimeError(f"อ่านประวัติไม่ได้: {self.mt5.last_error()}")

        def net(d):
            return d.profit + d.commission + d.swap + d.fee

        day_start = self.mt5.account_info().balance - sum(net(d) for d in deals)
        pnl = sum(p.profit + p.swap for p in found if p.magic == self.magic)
        for pid in {d.position_id for d in deals if d.symbol == self.symbol}:
            whole = self.mt5.history_deals_get(position=pid)
            if any(d.magic == self.magic and d.entry == self.mt5.DEAL_ENTRY_IN for d in whole):
                pnl += sum(net(d) for d in whole if d.time >= day0)
        return day_start, pnl

    def _open_risks(self, positions) -> list[float]:
        # ไม่มี SL = นับเสี่ยงเต็มเพดาน ให้บล็อกไม้ใหม่
        return [abs(p.open_price - p.stop_price) * p.lots * self.info.trade_contract_size if p.stop_price else float("inf")
                for p in positions]

    def manage(self) -> None:
        """บันทึกไม้ที่ปิดแล้ว, ปิดตอน flat / ถึงเพดานขาดทุน"""
        positions = self.broker.open_positions(self.symbol, self.magic)
        live_ids = {p.id for p in positions}
        for tr in [t for t in self.open if t.position_id not in live_ids]:
            d = self.broker.closed_deal_summary(tr.position_id)
            if d is None:
                continue
            pnl = d.profit + d.swap + d.commission
            reason = {"stop": "sl", "target": "tp"}.get(d.exit_reason, "bot_close")
            append_trade(self.dir / FILES["demo"], tr, d.exit_time.timestamp(), d.exit_price, reason, pnl)
            self.open.remove(tr)
            self.log("closed", position=tr.position_id, pnl=round(pnl, 2), reason=reason)
            self._save()
        if not positions:
            return
        now = self._server_now()
        day = int(now) // DAY
        day_start, pnl = self.day_numbers()
        if limit_hit(self.cfg["risk"], day_start, pnl) and self.halted_day != day:
            self.halted_day = day
            self._save()
            self.log("daily_limit", day_start=day_start, pnl=round(pnl, 2))
        flat = utc_minute(now) >= minutes(self.cfg["risk"]["flat_utc"]) or must_be_flat(now)
        for p in positions:
            opened_before_today = int(p.open_time.timestamp()) // DAY < day
            if flat or opened_before_today or self.halted_day == day:
                res = self.broker.close_position(p, self.cfg["orders"]["deviation_points"])
                self.log("close", position=p.id, ok=res.ok, message=res.message)

    def enter(self, sig) -> None:
        now = self._server_now()
        if now - sig.t > self.cfg["run"]["max_entry_delay_seconds"]:
            return
        if (self.dir / self.cfg["files"]["stop_file"]).exists() or self.halted_day == int(now) // DAY:
            return
        if entries_blocked(now):
            self.log("skip", why="early_close", setup=sig.setup, level=sig.level)
            return
        q = self.broker.quote(self.symbol)
        entry = q.ask if sig.side == LONG else q.bid
        levels = stop_and_target(sig.side, entry, sig.stop, self.cfg["orders"])
        if levels is None:
            self.log("skip", why="stop_out_of_range", setup=sig.setup, level=sig.level)
            return
        sl, tp = levels
        lot = self.cfg["risk"]["lot"]
        risk = abs(entry - sl) * lot * self.info.trade_contract_size
        day_start, pnl = self.day_numbers()
        positions = self.broker.open_positions(self.symbol, self.magic)
        why = entry_block(self.cfg["risk"], now, q.ask - q.bid, day_start, pnl, self._open_risks(positions), risk,
                          self.last_entry_t)
        if why:
            self.log("skip", why=why, setup=sig.setup, level=sig.level)
            return
        if self._account_id() != self.account:
            raise SystemExit("บัญชีใน MT5 เปลี่ยน → หยุด")
        comment = f"{self.cfg['run']['comment_prefix']}:{sig.setup}:{sig.level}"
        res = self.broker.market_order(self.symbol, sig.side, lot, sl, comment, self.magic,
                                       self.cfg["orders"]["deviation_points"], tp)
        self.log("order", ok=res.ok, message=res.message, side=sig.side, setup=sig.setup, level=sig.level,
                 trend=sig.trend, entry=res.fill_price or entry, sl=round(sl, 3), tp=round(tp, 3))
        if res.ok and res.position_id:
            self.last_entry_t = now
            self.open.append(Trade.from_signal(sig, now, res.fill_price or entry, sl, tp, risk, res.position_id))
            self._save()

    def run(self) -> None:
        sym, point = self.symbol, self.info.point
        feeder = Feeder(Engine(self.cfg))
        warm = {"M1": 3000, "M15": 2000, "H1": 1500}
        for _ in feeder.feed(*(rates(self.mt5, sym, tf, warm[tf], point) for tf in ("M1", "M15", "H1"))):
            pass
        self.log("start", symbol=sym, lot=self.cfg["risk"]["lot"], daily_loss_limit_pct=self.cfg["risk"]["daily_loss_limit_pct"])
        while True:
            try:
                if self._account_id() != self.account:
                    raise SystemExit("บัญชีใน MT5 เปลี่ยน → หยุด")
                if self.send:
                    self.manage()
                new = list(feeder.feed(*(rates(self.mt5, sym, tf, n, point) for tf, n in (("M1", 120), ("M15", 20), ("H1", 10)))))
                for bar, sig in new:
                    if self.book:
                        self.book.on_bar(bar)
                        self.book.pending = sig
                        if sig:
                            self.log("signal", **asdict(sig))
                if self.send and new and new[-1][1]:
                    self.enter(new[-1][1])
            except RuntimeError as e:
                self.log("error", message=str(e))
                if self.mt5.account_info() is None:
                    self.mt5.initialize()
            time.sleep(self.cfg["run"]["poll_seconds"])


def main() -> None:
    use_utf8_output()
    ap = argparse.ArgumentParser(prog="lab_bot")
    ap.add_argument("--send-orders", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--report", nargs="?", const="demo", choices=FILES)
    args = ap.parse_args()
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    if args.report:
        print(summarize(REPO_ROOT / cfg["files"]["runtime_dir"] / FILES[args.report]))
        return

    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise SystemExit(f"ต่อ MT5 ไม่ได้: {mt5.last_error()}")
    try:
        info = mt5.symbol_info(cfg["run"]["symbol"])
        if args.replay:
            replay(cfg, mt5, info, mt5.account_info().balance)
        else:
            Live(cfg, mt5, args.send_orders).run()
    except KeyboardInterrupt:
        pass
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
