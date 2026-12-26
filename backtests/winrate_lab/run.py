"""trial 48-52: กลยุทธ์ที่ตั้งใจให้ win rate สูง · กติกาและเกณฑ์อยู่ใน spec.md (ลงทะเบียนก่อนรัน)

python -m backtests.winrate_lab.run                      รัน in-sample ทุก trial
python -m backtests.winrate_lab.run --holdout <trial>    เปิด holdout ได้เมื่อ in-sample ผ่านทุกข้อเท่านั้น"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import numpy as np
import pandas as pd

from backtests.winrate_lab.fetch import GROUPS, load_config
from tools.backtest.config import load_backtest_config
from tools.backtest.costs import build_costs, rollover_charges
from tools.backtest.engine import LONG, REASON_TARGET, blackout_mask, run_backtest
from tools.backtest.metrics import summarize
from tools.backtest.protocol import build_signals, load_blackout_windows, params_hash, record_holdout_run, vary
from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT
from tools.news.config import load_events_config
from tools.risk.config import load_risk_config
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy
from tools.strategy.winrate import ny_clock

OUT = REPO_ROOT / "backtests" / "winrate_lab"
WORKERS = 12
DAYS_PER_YEAR = 365
WIDE_SPREAD_FROM, WIDE_SPREAD_TO = 1440 - 15, 120  # 16:45-19:00 นิวยอร์ก นับจาก rollover
CONTROL = {"gold_dip": ["XAGUSDm"], "gold_night_revert": ["XAGUSDm"]}
OVERRIDES = ("min_trades", "max_random_p", "min_win_rate", "min_positive_month_share", "holdout_min_trades", "holdout_min_win_rate")
INJECTED = ("point", "session", "symbol")  # ค่าที่ runner ใส่ตาม symbol ไม่ใช่พารามิเตอร์ของกลยุทธ์


def trial_symbols(cfg: dict, trial: str) -> list[str]:
    t = cfg["trials"][trial]
    return t.get("symbols", []) + [s for g in t.get("groups", []) for s in cfg["data"][g]] + t.get("extra_symbols", [])


def group_of(cfg: dict, symbol: str) -> str:
    return next(g for g in GROUPS if symbol in cfg["data"][g])


class Case:
    """ข้อมูล ต้นทุน และเงื่อนไขของ 1 กลยุทธ์ x 1 symbol · in-sample จะไม่โหลดข้อมูลหลังวันตัดเลย"""

    def __init__(self, trial: str, symbol: str, holdout: bool = False):
        cfg, self.bt, self.risk = load_config(), load_backtest_config(), load_risk_config()
        test, base = cfg["test"], REPO_ROOT / cfg["data"]["dir"] / symbol
        rule = cfg["trials"][trial].get("rule", trial)  # trial ที่ใช้กติกาเดิมกับ symbol อื่น
        self.symbol, self.module = symbol, load_strategy(rule)
        info = json.loads((base / "symbol_info.json").read_text(encoding="utf-8"))
        self.params = {**load_params(rule), "point": info["point"], "session": cfg["sessions"].get(symbol), "symbol": symbol}
        tf = self.params["timeframes"]
        self.cut = pd.Timestamp(test["in_sample_end_utc"], tz="UTC")
        end = pd.Timestamp.max.tz_localize("UTC") if holdout else self.cut

        def load(name):
            df = pd.read_parquet(base / f"{name}.parquet")
            return df[(df["time"] >= pd.Timestamp(test["start_utc"], tz="UTC")) & (df["time"] < end)].reset_index(drop=True)

        self.d1, self.bars = load(tf["direction"]), load(tf["signal"])
        spread = self.bars["spread"].astype(float)
        self.median_spread = float(spread[spread > 0].median())
        spread = spread.where(spread > 0, self.median_spread)
        self.bars["spread"] = spread
        offset, _ = ny_clock(self.bars["time"])
        self.fill_bars = self.bars.assign(spread=spread.where((offset < WIDE_SPREAD_FROM) & (offset >= WIDE_SPREAD_TO), spread * test["rollover_spread_multiple"]))
        windows = load_blackout_windows(REPO_ROOT / self.bt["run"]["events_file"], load_events_config())
        if windows is None:
            raise SystemExit("ไม่มีปฏิทินข่าว")
        self.blocked = blackout_mask(self.bars["time"], windows)
        self.costs = build_costs(symbol, info, self.bt)
        if cfg["trials"][trial].get("swap_scaled_to_price"):  # swap วันนี้เป็นจุดคงที่ แต่ราคาในอดีตต่ำกว่า จึงคิดเป็นสัดส่วนของราคา
            scale = float(self.bars["close"].median()) / info["bid"]
            self.costs = replace(self.costs, swap_long_points=self.costs.swap_long_points * scale, swap_short_points=self.costs.swap_short_points * scale)
        annual = cfg["conservative_swap_annual_pct"][group_of(cfg, symbol)] / 100 * float(self.bars["close"].median())
        self.conservative = replace(self.costs, swap_long_points=-annual / DAYS_PER_YEAR / info["point"], swap_short_points=-annual / DAYS_PER_YEAR / info["point"])
        self.min_stop = self.risk["limits"]["min_stop_spread_multiple"] * self.median_spread * info["point"]
        self.usd_per_price = info["volume_min"] * info["trade_tick_value"] / info["trade_tick_size"]

    def signals(self, params=None) -> pd.DataFrame:
        return build_signals(self.module, params or self.params, self.d1, self.bars)

    def run(self, costs=None, signals=None) -> pd.DataFrame:
        return run_backtest(self.fill_bars, self.signals() if signals is None else signals, costs or self.costs, self.blocked, min_stop_distance=self.min_stop)

    def fixed_exit(self, entry: np.ndarray, side: np.ndarray, stop: np.ndarray, hold: np.ndarray) -> np.ndarray:
        """net R ของการเข้าที่ราคาเปิดแท่ง entry และออกหลัง hold แท่งหรือโดน stop · เขียนแยกจาก engine เพื่อตรวจกันเอง"""
        c, b, n = self.costs, self.fill_bars, len(self.fill_bars)
        o, h, l = (b[k].to_numpy(float) for k in ("open", "high", "low"))
        spr = b["spread"].to_numpy(float) * c.point
        if not hasattr(self, "_nights"):
            self._nights = np.concatenate([[0], np.cumsum([rollover_charges(x, y, c) for x, y in zip(b["time"], b["time"].iloc[1:])])])
        fill = np.where(side == LONG, o[entry] + spr[entry] * (1 + c.slippage_spread_multiple), o[entry] - spr[entry] * c.slippage_spread_multiple)
        level = fill - side * stop
        exit_price, exit_bar, active = np.full(len(entry), np.nan), np.full(len(entry), n - 1), np.ones(len(entry), bool)
        for k in range(int(hold.max()) + 1):
            j = np.minimum(entry + k, n - 1)
            due = active & ((k == hold) | (entry + k >= n - 1))
            market = np.where(side == LONG, o[j] - spr[j] * c.slippage_spread_multiple, o[j] + spr[j] * (1 + c.slippage_spread_multiple))
            exit_price[due], exit_bar[due], active = market[due], j[due], active & ~due
            hit = active & np.where(side == LONG, l[j] <= level, h[j] + spr[j] >= level)
            worst = np.where(side == LONG, np.minimum(o[j], level), np.maximum(o[j] + spr[j], level)) - side * spr[j] * c.stop_slippage_spread_multiple
            exit_price[hit], exit_bar[hit], active = worst[hit], j[hit], active & ~hit
            if not active.any():
                break
        swap = np.where(side == LONG, c.swap_long_points, c.swap_short_points) * c.point * (self._nights[exit_bar] - self._nights[entry])
        return ((exit_price - fill) * side + swap) / stop


def random_means(case: Case, signals: pd.DataFrame, trades: pd.DataFrame, runs: int, seed: int, same_clock: bool = False) -> list[tuple[float, int]]:
    """(ผลรวม R, จำนวนไม้) ของแต่ละรอบสุ่ม: จำนวนไม้ สัดส่วน buy/sell เวลาถือ และสูตร stop เดียวกัน แต่สุ่มเวลาเข้า
    same_clock: สุ่มเฉพาะวัน คงเวลาของวันไว้ ใช้กับกลยุทธ์ที่ปิดในวันเดียว ไม่ให้ฝั่งสุ่มถือข้ามคืนแล้วเสียต้นทุนเพิ่ม"""
    if trades.empty:
        return [(0.0, 0)] * runs
    stop = signals["stop_ref"].to_numpy(float)
    rows = np.flatnonzero(signals["eligible"].to_numpy(bool) & np.isfinite(stop) & (stop >= case.min_stop))
    rows = rows[rows + 1 < len(signals)]
    rows = rows[~case.blocked[rows + 1]]
    rng, n = np.random.default_rng([seed, *case.symbol.encode()]), len(trades)
    pick = rng.choice(rows, (runs, n)).ravel()
    side = np.where(rng.random(runs * n) < (trades["side"] == LONG).mean(), 1, -1)
    held = np.maximum(trades["bars_held"].to_numpy(int), 1)
    if same_clock:
        clock, _ = ny_clock(case.bars["time"])
        clock = clock.to_numpy()
        source = rng.integers(0, n, runs * n)
        hold, wanted = held[source], clock[case.bars["time"].searchsorted(trades["entry_time"]) - 1][source]
        for minute in np.unique(wanted):
            mine = wanted == minute
            pick[mine] = rng.choice(rows[clock[rows] == minute], int(mine.sum()))
    else:
        hold = rng.choice(held, runs * n)
    r = case.fixed_exit(pick + 1, side, stop[pick], hold).reshape(runs, n)
    return [(float(x), n) for x in r.sum(axis=1)]


def engine_difference(case: Case, trades: pd.DataFrame) -> float:
    """ความต่างสูงสุดของ net R ระหว่าง engine กับ fixed_exit (ไม้ที่ออกด้วย target ไม่รวม เพราะ fixed_exit ไม่มี target)"""
    t = trades[~trades["exit_reason"].isin([REASON_TARGET, "end_of_data"])]
    if t.empty:
        return 0.0
    entry = case.fill_bars["time"].searchsorted(t["entry_time"])
    hold = t["bars_held"].to_numpy(int) + (t["exit_reason"] == "stop").to_numpy(int)
    return float(np.abs(case.fixed_exit(np.asarray(entry), t["side"].to_numpy(), t["stop_distance"].to_numpy(float), hold) - t["net_r"].to_numpy(float)).max())


def in_sample(job: tuple[str, str]) -> dict:
    trial, symbol = job
    cfg, case = load_config(), Case(trial, symbol)
    p, hours = case.params, case.params["timeframe_hours"]
    tf = p["timeframes"]
    problems = check_no_lookahead(case.module.generate_signals, case.d1, case.bars, p, hours[tf["direction"]], hours[tf["signal"]])
    if problems:
        raise SystemExit(f"{trial} {symbol}: มองเห็นอนาคต {problems}")
    signals = case.signals()
    trades = case.run(signals=signals)
    variants = {}
    for key, value in p.items():
        if key not in INJECTED and key not in p.get("sensitivity_exclude", []) and isinstance(value, (int, float)) and not isinstance(value, bool):
            for new in vary(value, case.bt["sensitivity"]["variation_pct"]):
                variants[f"{key}={new:g}"] = case.run(signals=case.signals({**p, key: new}))["net_r"].tolist()
    for key, values in p.get("sensitivity_values", {}).items():
        for new in values:
            variants[f"{key}={new:g}"] = case.run(signals=case.signals({**p, key: new}))["net_r"].tolist()
    return {
        "trial": trial, "symbol": symbol, "hash": params_hash({k: v for k, v in p.items() if k not in INJECTED}),
        "first": case.bars["time"].iloc[0], "last": case.bars["time"].iloc[-1], "skipped_tight": trades.attrs["skipped_too_tight"],
        "trades": trades.assign(symbol=symbol, min_lot_risk_usd=trades["stop_distance"] * case.usd_per_price),
        "stress": case.run(case.costs.stressed(case.bt["costs"]["stress_multiplier"]), signals)["net_r"].tolist(),
        "conservative": case.run(case.conservative, signals)["net_r"].tolist(), "variants": variants,
        "random": random_means(case, signals, trades, cfg["test"]["random_runs"], cfg["test"]["seed"], cfg["trials"][trial].get("random_same_clock", False)),
        "engine_difference": engine_difference(case, trades),
    }


def stats(r) -> dict:
    r = np.asarray(r, float)
    if len(r) < 2:
        return {"trades": len(r)}
    win, loss = r[r > 0], r[r < 0]
    aw, al = float(win.mean()) if len(win) else 0.0, float(-loss.mean()) if len(loss) else 0.0
    return {"trades": len(r), "win": round(float((r > 0).mean()), 3), "break_even_win": round(al / (aw + al), 3) if aw + al else None,
            "net_r": round(float(r.sum()), 2), "mean_r": round(float(r.mean()), 4), "se": round(float(r.std(ddof=1) / len(r) ** 0.5), 4),
            "pf": round(float(win.sum() / -loss.sum()), 3) if len(loss) else None, "avg_win": round(aw, 3), "avg_loss": round(al, 3)}


def monthly(trades: pd.DataFrame, risk_pct: float, first, last) -> dict:
    months = pd.period_range(first.tz_localize(None), last.tz_localize(None), freq="M")
    m = trades.groupby(trades["exit_time"].dt.tz_localize(None).dt.to_period("M"))["net_r"].sum().reindex(months, fill_value=0.0)
    return {"months": len(m), "positive_share": round(float((m > 0).mean()), 3), "mean_r": round(float(m.mean()), 2), "worst_r": round(float(m.min()), 2), "best_r": round(float(m.max()), 2),
            "mean_pct": round(float(m.mean()) * risk_pct, 2), "worst_pct": round(float(m.min()) * risk_pct, 2), "by_month": {str(k): round(float(v), 2) for k, v in m.items()}}


def pooled(parts: list[dict], cfg: dict) -> tuple[dict, pd.DataFrame]:
    trial = parts[0]["trial"]
    bt = load_backtest_config()
    crit = {**bt["criteria"], **cfg["criteria"], **{k: v for k, v in cfg["trials"][trial].items() if k in OVERRIDES}}
    trades = pd.concat([p["trades"] for p in parts if len(p["trades"])]).sort_values(["exit_time", "symbol"]).reset_index(drop=True)
    pool = lambda key: stats(np.concatenate([p[key] for p in parts]))
    total, stress, conservative = stats(trades["net_r"]), pool("stress"), pool("conservative")
    per_symbol = {p["symbol"]: stats(p["trades"]["net_r"]) for p in parts}
    variants = {k: stats(np.concatenate([p["variants"][k] for p in parts])) for k in parts[0]["variants"]}
    rand = np.array([sum(x[0] for x in run) / sum(x[1] for x in run) for run in zip(*(p["random"] for p in parts))])
    p_value = (1 + int((rand >= trades["net_r"].mean()).sum())) / (len(rand) + 1)
    first, last = min(p["first"] for p in parts), max(p["last"] for p in parts)
    n = bt["run"]["consistency_windows"]
    edges = pd.date_range(trades["entry_time"].min(), last, periods=n + 1)
    slices = [round(float(trades.loc[(trades["entry_time"] >= a) & (trades["entry_time"] < b), "net_r"].sum()), 2) for a, b in zip(edges, edges[1:])]
    risk_pct = cfg["test"]["report_risk_pct"]
    month = monthly(trades, risk_pct, trades["entry_time"].min(), last)
    share = lambda values: round(sum(v > 0 for v in values) / len(values), 3)
    symbol_share, variant_share = share([s.get("net_r", 0) for s in per_symbol.values()]), share([v.get("mean_r", 0) for v in variants.values()])
    at_least = lambda value, limit: (value, value is not None and value >= limit)
    checks = {
        "trades": at_least(total["trades"], crit["min_trades"]), "win rate": at_least(total["win"], crit["min_win_rate"]),
        "profit factor": at_least(total["pf"], crit["min_profit_factor"]), "random p": (round(p_value, 4), p_value <= crit["max_random_p"]),
        "costs x2 PF": at_least(stress.get("pf"), crit["stress_min_profit_factor"]), "conservative swap PF": at_least(conservative.get("pf"), 1.0),
        "positive slices": at_least(share(slices), crit["min_profitable_window_share"]), "positive variants": at_least(variant_share, crit["min_sensitivity_positive_share"]),
        "positive symbols": at_least(symbol_share, crit["min_positive_symbol_share"]), "positive months": at_least(month["positive_share"], crit["min_positive_month_share"]),
    }
    without_best = round(float(trades["net_r"].sum() - trades["net_r"].max()), 2)
    if cfg["trials"][trial].get("require_positive_without_best"):
        checks["net R without best trade"] = (without_best, without_best > 0)
    return {
        "trial": trial, "number": cfg["trials"][trial]["number"], "params_hash": parts[0]["hash"], "period": [str(first), str(last)], "pooled": total, "net_r_without_best": without_best,
        "gross_r": round(float(trades["gross_r"].sum()), 2), "avg_cost_r": round(float(trades["cost_r"].mean()), 4), "avg_bars_held": round(float(trades["bars_held"].mean()), 1),
        "drawdown_pct": summarize(trades, risk_pct)["max_drawdown_pct"], "per_symbol": per_symbol,
        "per_side": {name: stats(trades.loc[trades["side"] == side, "net_r"]) for name, side in (("buy", 1), ("sell", -1))},
        "exits": {k: int(v) for k, v in trades["exit_reason"].value_counts().items()}, "stress": stress, "conservative_swap": conservative, "slices_net_r": slices, "variants": variants,
        "random": {"mean_r": round(float(rand.mean()), 4), "p05": round(float(np.percentile(rand, 5)), 4), "p95": round(float(np.percentile(rand, 95)), 4), "p_value": round(p_value, 4)},
        "months": month, "min_lot_risk_usd_median": round(float(trades["min_lot_risk_usd"].median()), 2), "skipped_tight_stop": sum(p["skipped_tight"] for p in parts),
        "engine_difference_r": max(p["engine_difference"] for p in parts), "checks": {k: {"value": v, "pass": bool(ok)} for k, (v, ok) in checks.items()},
        "in_sample_passed": all(ok for _, ok in checks.values()),
    }, trades


def open_holdout(trial: str, cfg: dict) -> dict:
    path = OUT / f"{trial}.json"
    report = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not report.get("in_sample_passed"):
        raise SystemExit("in-sample ไม่ผ่านครบทุกข้อ ห้ามเปิด holdout (spec.md)")
    parts = {}
    mine = cfg["trials"][trial]
    for s in [x for x in trial_symbols(cfg, trial) if x not in mine.get("holdout_exclude", [])]:
        case = Case(trial, s, holdout=True)
        t = case.run()
        parts[s] = t[t["entry_time"] >= case.cut]
    trades = pd.concat(parts.values()).sort_values("exit_time")
    total, crit = stats(trades["net_r"]), {**cfg["criteria"], **{k: v for k, v in mine.items() if k in OVERRIDES}}
    record_holdout_run(load_backtest_config(), trial, "+".join(parts), report["params_hash"], {"trades": total["trades"], "profit_factor": total.get("pf")})
    passed = total["trades"] >= crit["holdout_min_trades"] and total["win"] >= crit["holdout_min_win_rate"] and (total["pf"] or 0) >= crit["holdout_min_profit_factor"] and total["net_r"] > 0
    report["holdout"] = {"pooled": total, "per_symbol": {s: stats(t["net_r"]) for s, t in parts.items()}, "months": monthly(trades, cfg["test"]["report_risk_pct"], pd.Timestamp(cfg["test"]["in_sample_end_utc"], tz="UTC"), trades["exit_time"].max()),
                         "drawdown_pct": summarize(trades, cfg["test"]["report_risk_pct"])["max_drawdown_pct"], "pass": bool(passed)}
    trades.to_csv(OUT / f"trades_{trial}_holdout.csv", index=False)
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return report["holdout"]


def print_summary(r: dict) -> None:
    t = r["pooled"]
    print(f"\n#{r['number']} {r['trial']}: {t['trades']} trades, win {t['win']:.1%} (break-even {t['break_even_win']:.1%}), net {t['net_r']}R, mean {t['mean_r']} (se {t['se']}), PF {t['pf']}, gross {r['gross_r']}R, cost {r['avg_cost_r']}R, DD {r['drawdown_pct']}%")
    print("  random", r["random"], "| buy", r["per_side"]["buy"].get("net_r"), "sell", r["per_side"]["sell"].get("net_r"), "| exits", r["exits"], "| engine diff", f"{r['engine_difference_r']:.1e}", "| min lot risk USD", r["min_lot_risk_usd_median"], "| tight", r["skipped_tight_stop"])
    print("  months", {k: v for k, v in r["months"].items() if k != "by_month"}, "slices", r["slices_net_r"])
    print("  symbols", {k: (v["trades"], v.get("win"), v.get("net_r")) for k, v in r["per_symbol"].items()})
    print("  checks", {k: (v["value"], "ok" if v["pass"] else "FAIL") for k, v in r["checks"].items()}, "=> PASSED" if r["in_sample_passed"] else "=> NOT SUPPORTED")


def main() -> None:
    use_utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--holdout", metavar="TRIAL")
    parser.add_argument("--trials", nargs="+", metavar="TRIAL", help="รันเฉพาะ trial ที่ระบุ")
    args, cfg = parser.parse_args(), load_config()
    chosen = args.trials or list(cfg["trials"])
    if args.holdout:
        print(json.dumps(open_holdout(args.holdout, cfg), indent=1, ensure_ascii=False))
        return
    jobs = [(t, s) for t in chosen for s in trial_symbols(cfg, t) + CONTROL.get(t, [])]
    with ProcessPoolExecutor(WORKERS) as pool:
        parts = list(pool.map(in_sample, jobs))
    for trial in chosen:
        mine = [p for p in parts if p["trial"] == trial]
        report, trades = pooled([p for p in mine if p["symbol"] not in CONTROL.get(trial, [])], cfg)
        report["controls"] = {p["symbol"]: stats(p["trades"]["net_r"]) for p in mine if p["symbol"] in CONTROL.get(trial, [])}
        trades.to_csv(OUT / f"trades_{trial}.csv", index=False)
        (OUT / f"{trial}.json").write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        print_summary(report)
        if report["controls"]:
            print("  controls", report["controls"])


if __name__ == "__main__":
    main()
