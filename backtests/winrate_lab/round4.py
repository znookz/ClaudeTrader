"""รอบ 4 (trial 65-67): รัน in-sample ครั้งเดียวแล้วตัดสินด้วยเกณฑ์ใน spec.md (round 4) กับเป้า 1-2% ต่อเดือน

python -m backtests.winrate_lab.round4"""
import json
import math
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from backtests.winrate_lab.fetch import load_config
from backtests.winrate_lab.pairs import pair_sample
from backtests.winrate_lab.run import OUT, WORKERS, Case, in_sample, monthly, stats, trial_symbols
from backtests.winrate_lab.target import assess, halt_probability, month_paths
from tools.backtest.config import load_backtest_config
from tools.console import use_utf8_output
from tools.risk.config import load_risk_config

TRIALS = ("fix_reversal", "gotobi", "pairs_revert")


def daily_t(trades: pd.DataFrame, last: pd.Timestamp) -> tuple[float, float]:
    """(t, p ด้านเดียว) ของผลรวม R ต่อวันทำการ · รวมเป็นวันก่อน เพราะไม้ในวันเดียวกันขยับไปด้วยกัน"""
    day = lambda t: t.dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()
    r = trades.groupby(day(trades["exit_time"]))["net_r"].sum()
    days = pd.bdate_range(day(trades["entry_time"]).min(), last.tz_convert("UTC").tz_localize(None).normalize()).union(r.index)
    r = r.reindex(days, fill_value=0.0)
    t = float(r.mean() / (r.std(ddof=1) / len(r) ** 0.5))
    return round(t, 2), round(0.5 * math.erfc(t / 2 ** 0.5), 4)


def sample(job: tuple[str, str | tuple[str, str]]) -> dict:
    trial, target = job
    if trial == "pairs_revert":
        return pair_sample(target)
    part, case = in_sample((trial, target)), Case(trial, target)
    part["stress"] = case.run(case.costs.stressed(load_config()["round4"]["stress_multiplier"]))["net_r"].tolist()
    return part


def evaluate(parts: list[dict], cfg: dict) -> tuple[dict, pd.DataFrame]:
    trial, crit = parts[0]["trial"], cfg["round4"]
    trades = pd.concat([p["trades"] for p in parts if len(p["trades"])]).sort_values(["exit_time", "symbol"]).reset_index(drop=True)
    first, last = trades["entry_time"].min(), max(p["last"] for p in parts)
    pool = lambda key: stats(np.concatenate([p[key] for p in parts]))
    total, stress, conservative = stats(trades["net_r"]), pool("stress"), pool("conservative")
    per_symbol = {p["symbol"]: stats(p["trades"]["net_r"]) for p in parts}
    variants = {k: stats(np.concatenate([p["variants"][k] for p in parts])) for k in parts[0]["variants"]}
    rand = np.array([sum(x[0] for x in run) / sum(x[1] for x in run) for run in zip(*(p["random"] for p in parts))])
    random_p = (1 + int((rand >= trades["net_r"].mean()).sum())) / (len(rand) + 1)
    t_value, t_p = daily_t(trades, last)
    edges = pd.date_range(first, last, periods=load_backtest_config()["run"]["consistency_windows"] + 1)
    slices = [round(float(trades.loc[(trades["entry_time"] >= a) & (trades["entry_time"] < b), "net_r"].sum()), 2) for a, b in zip(edges, edges[1:])]
    limits = load_risk_config()["limits"]
    goal = assess(trades, last, crit["target"], cfg["test"]["seed"], limits["risk_per_trade_pct"])
    if "risk_usd_needed" in goal:
        goal["halt_within_12_months"] = halt_probability(month_paths(trades, last), goal["risk_usd_needed"], crit["target"], limits["max_drawdown_pct"], cfg["test"]["seed"])
    share = lambda values: round(sum(v > 0 for v in values) / len(values), 3)
    need = crit["min_positive_share"]
    shares = {"positive slices": share(slices), "positive variants": share([v.get("mean_r", 0) for v in variants.values()]), "positive symbols": share([s.get("net_r", 0) for s in per_symbol.values()])}
    checks = {
        "trades": (total["trades"], total["trades"] >= crit["min_trades"]), "daily t p": (t_p, t_p <= crit["max_p"]), "random p": (round(random_p, 4), random_p <= crit["max_p"]),
        "costs x1.5 net R": (stress["net_r"], stress["net_r"] > 0), "conservative swap net R": (conservative["net_r"], conservative["net_r"] > 0),
        **{k: (v, v >= need) for k, v in shares.items()}, "goal 1% per month": (goal.get("risk_pct_needed"), goal["reachable"]),
    }
    return {
        "trial": trial, "number": cfg["trials"][trial]["number"], "params_hash": parts[0]["hash"], "period": [str(first), str(last)], "pooled": total, "daily_t": t_value, "daily_t_p": t_p,
        "gross_r": round(float(trades["gross_r"].sum()), 2), "avg_cost_r": round(float(trades["cost_r"].mean()), 4), "per_symbol": per_symbol,
        "exits": {k: int(v) for k, v in trades["exit_reason"].value_counts().items()}, "stress": stress, "conservative_swap": conservative, "slices_net_r": slices, "variants": variants,
        "random": {"mean_r": round(float(rand.mean()), 4), "p95": round(float(np.percentile(rand, 95)), 4), "p_value": round(random_p, 4)},
        "months": monthly(trades, limits["risk_per_trade_pct"], first, last), "engine_difference_r": max(p["engine_difference"] for p in parts), "goal": goal,
        "checks": {k: {"value": v, "pass": bool(ok)} for k, (v, ok) in checks.items()}, "in_sample_passed": all(ok for _, ok in checks.values()),
    }, trades


def main() -> None:
    use_utf8_output()
    cfg = load_config()
    jobs = [(t, s) for t in TRIALS[:2] for s in trial_symbols(cfg, t)] + [(TRIALS[2], tuple(x)) for x in cfg["pairs"]["list"]]
    with ProcessPoolExecutor(WORKERS) as pool:
        parts = list(pool.map(sample, jobs))
    for trial in TRIALS:
        report, trades = evaluate([p for p in parts if p["trial"] == trial], cfg)
        trades.to_csv(OUT / f"trades_{trial}.csv", index=False)
        (OUT / f"{trial}.json").write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        t = report["pooled"]
        print(f"\n#{report['number']} {trial}: {t['trades']} trades, win {t['win']:.1%} (break-even {t['break_even_win']:.1%}), net {t['net_r']}R, mean {t['mean_r']}, PF {t['pf']}, gross {report['gross_r']}R, cost {report['avg_cost_r']}R, t {report['daily_t']}")
        print("  random", report["random"], "exits", report["exits"], "engine diff", f"{report['engine_difference_r']:.1e}", "slices", report["slices_net_r"])
        print("  symbols", {k: (v["trades"], v.get("win"), v.get("net_r")) for k, v in report["per_symbol"].items()})
        print("  variants", {k: v.get("mean_r") for k, v in report["variants"].items()})
        print("  goal", report["goal"])
        print("  checks", {k: (v["value"], "ok" if v["pass"] else "FAIL") for k, v in report["checks"].items()}, "=> PASSED" if report["in_sample_passed"] else "=> NOT SUPPORTED")


if __name__ == "__main__":
    main()
