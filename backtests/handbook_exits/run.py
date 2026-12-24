"""python -m backtests.handbook_exits.run : กติกาออกก่อน บนจุดเข้าของ handbook_bot (ดู spec.md) · ใช้ข้อมูลใน data/handbook ไม่ต่อ MT5"""
import csv
import json
import tomllib
from dataclasses import replace
from datetime import datetime, timezone

from backtests.lab_exits.run import mean_t
from handbook_bot import backtest
from handbook_bot.config import load
from handbook_bot.data import load_history
from handbook_bot.engine import M15
from handbook_bot.news import load_news
from handbook_bot.paper import PaperBook
from handbook_bot.risk import DAY
from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT

RULES = ("hold", "A", "C", "D", "E", "F", "G")


class ExitBook(PaperBook):
    """PaperBook เดิม + กติกาออกก่อน · ราคาเป็น tick, ราคาปิดของ Sell บวก Spread"""

    def __init__(self, *args, rule: str, p: dict):
        super().__init__(*args)
        self.rule, self.p = rule, p

    def open(self, plan, t):
        self.risk = abs(plan.entry - plan.sl)
        self.target = abs(plan.tp - plan.entry)
        if self.rule == "D":
            plan = replace(plan, tp=plan.entry + plan.dir * round(self.p["tp_r"] * self.risk))
        self.seen, self.swing, self.pending = [], None, False
        return super().open(plan, t)

    def on_bar(self, b, seconds):
        pos = self.position
        if pos is None:
            return None
        d = pos.plan.dir
        off = b.spread if d < 0 else 0
        if self.pending and not (pos.deadline is not None and b.t >= pos.deadline):
            return self._close(b.o + off - d * self.slippage, b.t, "RULE", self.slippage, off)
        done = super().on_bar(b, seconds)
        if done:
            return done
        self._update(pos, b, d, off)
        return None

    def _update(self, pos, b, d, off):
        rule, entry, n = self.rule, pos.plan.entry, self.p["swing_n"]
        best = b.h if d > 0 else b.l + off
        run = d * (best - entry)
        gain = d * (b.c + off - entry)
        new_sl = None
        self.seen.append(b)
        if len(self.seen) >= 2 * n + 1:  # pivot ที่เกิดระหว่างถือเท่านั้น (รวมแท่งเข้า)
            seg = self.seen[-(2 * n + 1):]
            values = [x.l if d > 0 else x.h for x in seg]
            mid = values[n]
            if mid == (min(values) if d > 0 else max(values)) and values.count(mid) == 1:
                self.swing = mid
        broken = self.swing is not None and d * (b.c - self.swing) < 0
        if rule == "A":
            self.pending = broken
        elif rule == "F":
            self.pending = broken and gain >= self.p["lock_min_r"] * self.risk
        elif rule in ("C", "E"):
            if run >= self.p["be_trigger_r"] * self.risk and d * (entry - pos.plan.sl) > 0:
                new_sl = entry
            moved = new_sl is not None or d * (pos.plan.sl - entry) >= 0
            if rule == "E" and moved and self.swing is not None and d * (self.swing - (new_sl or pos.plan.sl)) > 0:
                new_sl = self.swing
        elif rule == "G" and run >= self.p["arm_frac"] * self.target:
            floor = entry + d * round(self.p["keep_frac"] * self.target)
            if d * (floor - pos.plan.sl) > 0:
                new_sl = floor
        if new_sl is not None:
            pos.plan = replace(pos.plan, sl=new_sl)


def main() -> None:
    use_utf8_output()
    p = tomllib.loads((REPO_ROOT / "config" / "handbook_exits.toml").read_text(encoding="utf-8"))
    cfg = load(variant=p["variant"])
    bars, spec, _ = load_history(cfg)
    news = load_news(cfg) if cfg["backtest"]["use_news"] else None
    base = bars["M15"]
    index = {b.t: i for i, b in enumerate(base)}
    split = datetime.fromisoformat(p["split_date"]).replace(tzinfo=timezone.utc).timestamp()

    books, replays = {}, {}
    for rule in RULES:
        def make(*args, rule=rule):
            books[rule] = ExitBook(*args, rule=rule, p=p)
            return books[rule]

        backtest.PaperBook = make
        replays[rule] = backtest.run(bars, spec, cfg, news, p["balance"])
    backtest.PaperBook = PaperBook

    rows = []
    for tr in replays["hold"].trades:
        row = {"open_utc": datetime.fromtimestamp(tr.open_t, timezone.utc).strftime("%Y-%m-%d %H:%M"),
               "setup": tr.plan.setup, "side": tr.plan.dir, "day": tr.open_t // DAY,
               "half": "before" if tr.open_t < split else "from"}
        for rule in RULES:
            h = books["hold"]
            book = ExitBook(h.spec, h.policy, h.slippage, h.commission_per_lot, h.rollover_hour, rule=rule, p=p)
            book.open(tr.plan, tr.open_t)
            done = None
            for b in base[index[tr.open_t]:]:
                done = book.on_bar(b, M15)
                if done:
                    break
            row[rule], row[f"{rule}_why"] = done.r, done.reason
        assert abs(row["hold"] - tr.r) < 1e-9, ("paired hold differs from the backtest", row["open_utc"])
        rows.append(row)

    report = {"trades": len(rows), "first": rows[0]["open_utc"], "last": rows[-1]["open_utc"], "rules": {}}
    days = [x["day"] for x in rows]
    for rule in RULES:
        mean, se, t = mean_t([x[rule] for x in rows], days)
        tr = replays[rule].trades
        out = {"win": sum(x[rule] > 0 for x in rows) / len(rows), "mean_r": mean, "se": se, "t": t,
               "total_r": sum(x[rule] for x in rows), "profitable": mean > 0 and t >= p["t_min"],
               "replay": {"trades": len(tr), "net_r": sum(x.r for x in tr), "net_usd": sum(x.net for x in tr)}}
        if rule != "hold":
            out["diff_r"], out["diff_se"], out["diff_t"] = mean_t([x[rule] - x["hold"] for x in rows], days)
            halves = {h: [x[rule] - x["hold"] for x in rows if x["half"] == h] for h in ("before", "from")}
            out["diff_halves"] = {h: sum(v) / len(v) for h, v in halves.items() if v}
            out["better_than_hold"] = (len(rows) >= p["min_trades"] and out["diff_r"] > 0 and out["diff_t"] >= p["t_min"]
                                       and len(out["diff_halves"]) == 2 and all(v > 0 for v in out["diff_halves"].values()))
        report["rules"][rule] = out

    folder = REPO_ROOT / p["out_dir"]
    (folder / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    with open(folder / "trades.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
