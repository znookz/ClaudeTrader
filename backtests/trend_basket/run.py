"""trial 47: donchian_trend ชุดเดิมกับ 3 คู่เงิน รวมผลเป็นตะกร้าเดียว (กติกาอยู่ใน spec.md)

python -m backtests.trend_basket.run --check    คำนวณเฉพาะ EURUSD ซึ่งรู้ผลแล้ว ใช้ตรวจโค้ด
python -m backtests.trend_basket.run            รัน in-sample ทั้ง 3 คู่
python -m backtests.trend_basket.run --holdout  เปิด holdout ได้เมื่อ in-sample ผ่านทุกข้อเท่านั้น"""
import argparse
import json
import tomllib
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from tools.analysis.report import load_validated
from tools.backtest.baseline import build_random_signals
from tools.backtest.config import load_backtest_config
from tools.backtest.costs import build_costs
from tools.backtest.engine import run_backtest
from tools.backtest.metrics import summarize
from tools.backtest.protocol import build_signals, load_blackout_windows, make_sim, params_hash, record_holdout_run, run_range, vary
from tools.console import use_utf8_output
from tools.data import store
from tools.data.config import REPO_ROOT, data_dir, load_market_config
from tools.news.config import load_events_config
from tools.risk.config import load_risk_config
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy

OUT = REPO_ROOT / "backtests" / "trend_basket"
REPORT = OUT / "report.json"
DAYS_PER_YEAR = 365


def load_config() -> dict:
    return tomllib.loads((REPO_ROOT / "config" / "trend_basket.toml").read_text(encoding="utf-8"))


def stats(r) -> dict:
    r = np.asarray(r, float)
    if not len(r):
        return {"trades": 0, "net_r": 0.0, "mean_r": None, "se": None, "pf": None, "win": None}
    loss = -r[r < 0].sum()
    return {"trades": len(r), "net_r": round(float(r.sum()), 2), "mean_r": round(float(r.mean()), 4),
            "se": round(float(r.std(ddof=1) / len(r) ** 0.5), 4) if len(r) > 1 else None,
            "pf": round(float(r[r > 0].sum() / loss), 3) if loss else None, "win": round(float((r > 0).mean()), 3)}


class Pair:
    """ข้อมูล สัญญาณ และต้นทุนของคู่เงินหนึ่งคู่"""

    def __init__(self, symbol: str, cfg: dict):
        market, self.bt = load_market_config(), load_backtest_config()
        self.risk, base = load_risk_config(), data_dir(market)
        self.symbol, self.params, self.module = symbol, load_params(cfg["strategy"]), load_strategy(cfg["strategy"])
        if params_hash(self.params) != cfg["params_hash"]:
            raise SystemExit("พารามิเตอร์ไม่ตรงกับที่ลงทะเบียนไว้")
        tf, hours = self.params["timeframes"], market["timeframe_hours"]
        self.d1, _ = load_validated(base, symbol, tf["direction"], market)
        self.h4, _ = load_validated(base, symbol, tf["signal"], market)
        info = json.loads((base / symbol / store.SYMBOL_INFO_FILE).read_text(encoding="utf-8"))
        problems = check_no_lookahead(self.module.generate_signals, self.d1, self.h4, self.params, hours[tf["direction"]], hours[tf["signal"]])
        if problems:
            raise SystemExit(f"{symbol}: มองเห็นอนาคต {problems}")
        windows = load_blackout_windows(REPO_ROOT / self.bt["run"]["events_file"], load_events_config())
        if windows is None:
            raise SystemExit("ไม่มีปฏิทินข่าว")
        self.sim = make_sim(self.h4, info, windows, None, self.bt, self.risk, False)
        self.costs = build_costs(symbol, info, self.bt)
        self.split = int((self.h4["time"] <= pd.Timestamp(cfg["in_sample_last_bar"])).sum())
        yearly = cfg["swap"]["conservative_annual_pct"] / 100 * float(self.h4["close"].iloc[:self.split].median())
        points = -yearly / DAYS_PER_YEAR / self.costs.point
        self.conservative = replace(self.costs, swap_long_points=points, swap_short_points=points)
        self.usd_per_price = info["volume_min"] * info["trade_tick_value"] / info["trade_tick_size"]

    def run(self, costs=None, params=None, holdout=False) -> pd.DataFrame:
        signals = build_signals(self.module, params or self.params, self.d1, self.h4)
        lo, hi = (self.split, len(self.h4)) if holdout else (0, self.split)
        return run_range(self.h4, signals, costs or self.costs, self.sim, lo, hi)

    def random_runs(self, trades: pd.DataFrame) -> list[tuple[float, int]]:
        """(ผลรวม R, จำนวนไม้) ของแต่ละรอบสุ่ม · วิธีเดียวกับ tools.backtest.baseline แต่คืนทุกรอบเพื่อนำมารวมกัน"""
        b, window = self.bt["baseline"], self.h4.iloc[:self.split].reset_index(drop=True)
        eligible = np.flatnonzero(~self.sim.blocked[:self.split])
        eligible = eligible[eligible >= int(window["time"].searchsorted(trades["entry_time"].min()))]
        stops, holds = trades["stop_distance"].to_numpy(float), np.maximum(trades["bars_held"].to_numpy(int), 1)
        rng, out = np.random.default_rng([b["seed"], *self.symbol.encode()]), []
        for _ in range(b["runs"]):
            sig = build_random_signals(len(window), window["time"], eligible, len(trades), float((trades["side"] == 1).mean()), stops, holds, None, rng)
            r = run_backtest(window, sig, self.costs, self.sim.blocked[:self.split])["net_r"]
            out.append((float(r.sum()), len(r)))
        return out


def in_sample(symbol: str) -> dict:
    cfg = load_config()
    p = Pair(symbol, cfg)
    base = p.run()
    variants = {}
    for key, value in p.params.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            for new in vary(value, p.bt["sensitivity"]["variation_pct"]):
                variants[f"{key}={new}"] = p.run(params={**p.params, key: new})["net_r"].tolist()
    return {"symbol": symbol, "trades": base.assign(symbol=symbol, min_lot_risk_usd=base["stop_distance"] * p.usd_per_price),
            "stress": p.run(p.costs.stressed(p.bt["costs"]["stress_multiplier"]))["net_r"].tolist(),
            "conservative": p.run(p.conservative)["net_r"].tolist(), "variants": variants, "random": p.random_runs(base),
            "first": p.h4["time"].iloc[0], "last": p.h4["time"].iloc[p.split - 1],
            "swap_points": {"broker": [p.costs.swap_long_points, p.costs.swap_short_points], "conservative": round(p.conservative.swap_long_points, 1)}}


def pooled_report(parts: list[dict], cfg: dict) -> tuple[dict, pd.DataFrame]:
    bt, risk = load_backtest_config(), load_risk_config()["limits"]
    crit = {**bt["criteria"], **cfg["criteria"]}
    trades = pd.concat([p["trades"] for p in parts]).sort_values(["exit_time", "symbol"]).reset_index(drop=True)
    pool = lambda key: stats(np.concatenate([p[key] for p in parts]))
    total, stress, conservative = stats(trades["net_r"]), pool("stress"), pool("conservative")
    per_symbol = {p["symbol"]: stats(p["trades"]["net_r"]) for p in parts}
    variants = {k: stats(np.concatenate([p["variants"][k] for p in parts])) for k in parts[0]["variants"]}
    rand = np.array([sum(x[0] for x in runs) / max(1, sum(x[1] for x in runs)) for runs in zip(*(p["random"] for p in parts))])
    mean = float(trades["net_r"].mean())
    p_value = (1 + int((rand >= mean).sum())) / (len(rand) + 1)
    n = bt["run"]["consistency_windows"]
    edges = pd.date_range(min(p["first"] for p in parts), max(p["last"] for p in parts), periods=n + 1)
    slices = [round(float(trades.loc[(trades["entry_time"] >= a) & (trades["entry_time"] < b), "net_r"].sum()), 2) for a, b in zip(edges, edges[1:])]
    drawdown = summarize(trades, risk["risk_per_trade_pct"])["max_drawdown_pct"]
    share = lambda values: sum(v > 0 for v in values) / len(values)
    ok = lambda value, limit: value is not None and value >= limit
    checks = {
        "1 trades": (total["trades"], total["trades"] >= crit["min_trades"]),
        "2 profit factor": (total["pf"], ok(total["pf"], crit["min_profit_factor"])),
        "3 random p": (round(p_value, 4), p_value <= crit["max_random_baseline_p_value"]),
        "4 positive pairs": (sum(s["net_r"] > 0 for s in per_symbol.values()), sum(s["net_r"] > 0 for s in per_symbol.values()) >= crit["min_positive_symbols"]),
        "5 costs x2 PF": (stress["pf"], ok(stress["pf"], crit["stress_min_profit_factor"])),
        "6 conservative swap PF": (conservative["pf"], ok(conservative["pf"], 1.0)),
        "7 positive slices": (share(slices), share(slices) >= crit["min_profitable_window_share"]),
        "8 positive variants": (share([v["mean_r"] or 0 for v in variants.values()]), share([v["mean_r"] or 0 for v in variants.values()]) >= crit["min_sensitivity_positive_share"]),
        "9 drawdown %": (drawdown, drawdown <= risk["max_drawdown_pct"]),
    }
    budget = cfg["executability"]["capital"] * cfg["executability"]["risk_pct"] / 100
    known = "EURUSDm"
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(), "params_hash": cfg["params_hash"],
        "in_sample": [str(edges[0]), str(edges[-1])], "pooled": total, "gross_r": round(float(trades["gross_r"].sum()), 2),
        "avg_cost_r": round(float(trades["cost_r"].mean()), 4), "per_symbol": per_symbol,
        "new_pairs_only": stats(trades.loc[trades["symbol"] != known, "net_r"]),
        "per_side": {name: stats(trades.loc[trades["side"] == side, "net_r"]) for name, side in (("buy", 1), ("sell", -1))},
        "stress": stress, "conservative_swap": conservative, "slices_net_r": slices, "variants": variants,
        "random": {"runs": len(rand), "mean_r": round(float(rand.mean()), 4), "p05": round(float(np.percentile(rand, 5)), 4), "p95": round(float(np.percentile(rand, 95)), 4), "p_value": round(p_value, 4)},
        "swap_points": {p["symbol"]: p["swap_points"] for p in parts},
        "min_lot_within_budget_share": round(float((trades["min_lot_risk_usd"] <= budget).mean()), 3),
        "checks": {k: {"value": v, "pass": bool(passed)} for k, (v, passed) in checks.items()},
        "in_sample_passed": all(passed for _, passed in checks.values()),
    }, trades


def holdout(cfg: dict) -> dict:
    report = json.loads(REPORT.read_text(encoding="utf-8")) if REPORT.exists() else {}
    if not report.get("in_sample_passed"):
        raise SystemExit("in-sample ไม่ผ่านครบทุกข้อ ห้ามเปิด holdout (spec.md)")
    pairs = {s: Pair(s, cfg).run(holdout=True)["net_r"] for s in cfg["symbols"]}
    result = stats(np.concatenate(list(pairs.values())))
    record_holdout_run(load_backtest_config(), "trend_basket", "+".join(cfg["symbols"]), cfg["params_hash"], {"trades": result["trades"], "profit_factor": result["pf"]})
    passed = result["trades"] >= cfg["criteria"]["holdout_min_trades"] and result["mean_r"] > 0 and (result["pf"] or 0) >= load_backtest_config()["criteria"]["holdout_min_profit_factor"]
    report["holdout"] = {"pooled": result, "per_symbol": {s: stats(r) for s, r in pairs.items()}, "pass": passed}
    return report


def main() -> None:
    use_utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    cfg = load_config()
    if args.check:
        part = in_sample("EURUSDm")
        rand = np.array([r / max(1, n) for r, n in part["random"]])
        print(stats(part["trades"]["net_r"]), "gross", round(float(part["trades"]["gross_r"].sum()), 2), "last bar", part["last"], "random mean", round(float(rand.mean()), 4))
        return
    if args.holdout:
        report = holdout(cfg)
    else:
        with ProcessPoolExecutor(len(cfg["symbols"])) as pool:
            parts = list(pool.map(in_sample, cfg["symbols"]))
        report, trades = pooled_report(parts, cfg)
        trades.to_csv(OUT / "trades.csv", index=False)
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps(report, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
