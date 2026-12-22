"""Backtest แบบป้อนทีละแท่ง ใช้ Engine/decide/PaperBook ชุดเดียวกับตอนรันสด

    python -m handbook_bot.backtest [--balance 1000] [--tag ชื่อ] [--no-news] [--no-cost]"""
import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field

from .config import load, rules_from, to_ticks
from .data import load_history
from .detectors import Bar
from .engine import M5, M15, OPENED, Engine, Event, Outcome, Signal
from .feed import Feeder
from .news import load_news
from .paper import PaperBook, Trade
from .risk import ContractSpec, Ledger, News, Policy, Quote, decide


@dataclass
class Result:
    trades: list[Trade]
    events: Counter
    events_by_setup: Counter
    decisions: list[dict]
    equity: list[tuple[int, float]]
    first_t: int
    last_t: int
    n_bars: int
    log: list[Event] = field(default_factory=list)


class BacktestGate:
    """G1: ราคาที่ใช้คิด = ราคาเปิดของแท่งถัดจากแท่งยืนยัน (Buy บวก Spread)"""

    def __init__(self, base: list[Bar], sec: int, book: PaperBook, ledger: Ledger, policy: Policy, spec: ContractSpec, news: News | None):
        self.base, self.sec, self.book, self.ledger = base, sec, book, ledger
        self.policy, self.spec, self.news = policy, spec, news
        self.k = -1
        self.decisions: list[dict] = []

    def position_open(self) -> bool:
        return self.book.position is not None

    def quote(self, t: int) -> Quote | None:
        nxt = self.base[self.k + 1] if self.k + 1 < len(self.base) else None
        if nxt is None or nxt.t != t:
            return None
        return Quote(nxt.o, nxt.o + nxt.spread)

    def try_open(self, sig: Signal) -> Outcome:
        d = decide(sig, self.quote(sig.t), self.policy, self.spec, self.ledger, self.news)
        self.decisions.append({"t": sig.t, "setup": sig.setup, "dir": sig.dir, "status": d.outcome.status, "codes": d.outcome.codes, "text": d.outcome.text,
                               "plan": sig.plan_id, "zone": sig.zone_kind, "rr": d.order.rr if d.order else None})
        if d.outcome.status == OPENED:
            self.book.open(d.order, sig.t)
            self.ledger.on_open(sig.t)
        return d.outcome


def run(bars: dict[str, list[Bar]], spec: ContractSpec, cfg: dict, news: News | None, balance: float | None = None,
        until: int | None = None, keep_log: bool = False) -> Result:
    rules = rules_from(cfg, spec.tick_size)
    policy = Policy.from_config(cfg, rules, spec.tick_size)
    bt = cfg["backtest"]
    counts, by_setup, log = Counter(), Counter(), []

    def on_event(e: Event) -> None:
        counts[(e.kind, e.code)] += 1
        if keep_log:
            log.append(e)

    engine = Engine(rules, on_event)
    ledger = Ledger(balance or bt["initial_balance"])
    book = PaperBook(spec, policy, to_ticks(bt["slippage"], spec.tick_size), bt["commission_per_lot"], bt["rollover_hour"])
    base, sec = (bars["M5"], M5) if rules.m5_mode else (bars["M15"], M15)
    gate = BacktestGate(base, sec, book, ledger, policy, spec, news)
    feeder = Feeder(engine)
    equity = [(base[0].t, ledger.balance)]
    n = 0
    for k, b in enumerate(base):
        if until is not None and b.t + sec > until:
            break
        n += 1
        gate.k = k
        ledger.roll(b.t)
        tr = book.on_bar(b, sec)
        if tr:
            ledger.on_close(tr.close_t, tr.net)
            equity.append((tr.close_t, ledger.balance))
        if rules.m5_mode:
            feeder.step_m5(bars, b, gate)
        else:
            feeder.step_m15(bars, b, gate)
    for d in gate.decisions:
        by_setup[(d["setup"], d["status"])] += 1
    return Result(book.trades, counts, by_setup, gate.decisions, equity, base[0].t, base[n - 1].t, n, log)


def main() -> int:
    from .report import write_report

    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--balance", type=float)
    ap.add_argument("--tag", default="")
    ap.add_argument("--m5", action="store_true", help="โหมด M5 (12.10) แทนค่าใน config")
    ap.add_argument("--variant", default="", help="ชื่อใน config/handbook_variants.toml")
    ap.add_argument("--no-news", action="store_true")
    ap.add_argument("--no-cost", action="store_true", help="Spread/Slippage = 0 (ใช้ตรวจว่าต้นทุนทำงาน ไม่ใช่ผลที่ใช้อ้างอิง)")
    a = ap.parse_args()
    cfg = load(variant=a.variant)
    cfg["rules"]["m5_mode"] |= a.m5
    bars, spec, meta = load_history(cfg)
    if a.no_cost:
        bars = {n: [x._replace(spread=0) for x in seq] for n, seq in bars.items()}
        cfg["backtest"]["slippage"] = cfg["backtest"]["commission_per_lot"] = 0.0
    news = None if a.no_news or not cfg["backtest"]["use_news"] else load_news(cfg)
    balance = a.balance or cfg["backtest"]["initial_balance"]
    res = run(bars, spec, cfg, news, balance)
    print(write_report(res, bars, spec, meta, cfg, balance, news is not None, "_".join(x for x in (a.variant, a.tag or str(int(balance))) if x)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
