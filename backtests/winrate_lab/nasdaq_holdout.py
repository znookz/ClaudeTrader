"""trial 57: index_ibs กับ USTEC บน holdout 2024-2026 เปิดได้ครั้งเดียว (กติกาใน spec.md)

python -m backtests.winrate_lab.nasdaq_holdout --rehearse   ซ้อมกับ in-sample ที่รู้ผลแล้ว ไม่แตะ holdout
python -m backtests.winrate_lab.nasdaq_holdout --open       เปิด holdout (ทำได้ครั้งเดียว และต้อง commit กติกาก่อน)"""
import argparse
import json
import subprocess
from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from backtests.winrate_lab.run import DAYS_PER_YEAR, INJECTED, OUT, Case, engine_difference, group_of, load_config, monthly, random_means, stats
from tools.backtest.engine import run_backtest
from tools.backtest.metrics import summarize
from tools.backtest.protocol import params_hash, record_holdout_run
from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT

RESULT = OUT / "nasdaq_holdout.json"
REGISTERED = ("backtests/winrate_lab", "config/winrate_lab.toml", "config/backtest.toml", "tools/strategy/winrate.py", "tools/backtest", "strategies/index_ibs")


REHEARSAL_START = "2022-01-01"  # ช่วงใน in-sample ที่ใช้ซ้อมการตัดข้อมูล


def window(cfg: dict, rule: str, symbol: str, holdout: bool, start: pd.Timestamp | None = None) -> tuple[Case, pd.DataFrame]:
    """สัญญาณคำนวณจากข้อมูลทั้งหมด (ค่าเฉลี่ยต้องอุ่นเครื่อง) แล้วตัดเหลือช่วงที่ทดสอบ · ค่า swap คิดตามราคาของช่วงนั้น"""
    case = Case(rule, symbol, holdout=holdout)
    signals = case.signals()
    if start is None:
        return case, signals
    raw = json.loads((REPO_ROOT / cfg["data"]["dir"] / symbol / "symbol_info.json").read_text(encoding="utf-8"))
    keep = (case.bars["time"] >= start).to_numpy()
    case.bars, case.fill_bars = case.bars[keep].reset_index(drop=True), case.fill_bars[keep].reset_index(drop=True)
    case.blocked, signals = case.blocked[keep], signals[keep].reset_index(drop=True)
    price = float(case.bars["close"].median())
    scale = price / raw["bid"]
    points = -cfg["conservative_swap_annual_pct"][group_of(cfg, symbol)] / 100 * price / DAYS_PER_YEAR / raw["point"]
    case.costs = replace(case.costs, swap_long_points=raw["swap_long"] * scale, swap_short_points=raw["swap_short"] * scale)
    case.conservative = replace(case.costs, swap_long_points=points, swap_short_points=points)
    return case, signals


def judge(case: Case, signals: pd.DataFrame, cfg: dict) -> tuple[dict, pd.DataFrame]:
    c, risk_pct = cfg["nasdaq_holdout"], cfg["test"]["report_risk_pct"]
    run = lambda costs: run_backtest(case.fill_bars, signals, costs, case.blocked, min_stop_distance=case.min_stop)
    trades = run(case.costs)
    net = trades["net_r"]
    total, stress, conservative = stats(net), stats(run(case.costs.stressed(case.bt["costs"]["stress_multiplier"]))["net_r"]), stats(run(case.conservative)["net_r"])
    rand = np.array([r / n for r, n in random_means(case, signals, trades, c["random_runs"], cfg["test"]["seed"])])
    p_value = (1 + int((rand >= net.mean()).sum())) / (len(rand) + 1)
    years = {int(y): round(float(v), 2) for y, v in net.groupby(trades["entry_time"].dt.year).sum().items()}
    no_best = round(float(net.sum() - net.max()), 2)
    checks = {
        "trades": (total["trades"], total["trades"] >= c["min_trades"]), "win rate": (total["win"], total["win"] >= c["min_win_rate"]),
        "profit factor": (total["pf"], total["pf"] >= c["min_profit_factor"]), "random p": (round(p_value, 4), p_value <= c["max_random_p"]),
        "costs x2 PF": (stress["pf"], stress["pf"] >= c["stress_min_profit_factor"]),
        "conservative swap PF": (conservative["pf"], conservative["pf"] >= c["conservative_min_profit_factor"]),
        "net R without best trade": (no_best, no_best > 0), "positive years": (years, sum(v > 0 for v in years.values()) >= c["min_positive_years"]),
    }
    return {
        "trial": c["number"], "rule": c["rule"], "symbol": case.symbol, "params_hash": params_hash({k: v for k, v in case.params.items() if k not in INJECTED}),
        "period": [str(case.bars["time"].iloc[0]), str(case.bars["time"].iloc[-1])], "pooled": total, "gross_r": round(float(trades["gross_r"].sum()), 2),
        "avg_cost_r": round(float(trades["cost_r"].mean()), 4), "exits": {k: int(v) for k, v in trades["exit_reason"].value_counts().items()},
        "random": {"mean_r": round(float(rand.mean()), 4), "p95": round(float(np.percentile(rand, 95)), 4), "p_value": round(p_value, 4)},
        "stress": stress, "conservative_swap": conservative, "drawdown_pct": summarize(trades, risk_pct)["max_drawdown_pct"],
        "months": monthly(trades, risk_pct, case.bars["time"].iloc[0], case.bars["time"].iloc[-1]), "engine_difference_r": engine_difference(case, trades),
        "swap_long_points": round(case.costs.swap_long_points, 1), "price_change_pct": round((float(case.bars["close"].iloc[-1]) / float(case.bars["open"].iloc[0]) - 1) * 100, 1),
        "checks": {k: {"value": v, "pass": bool(ok)} for k, (v, ok) in checks.items()}, "passed": bool(all(ok for _, ok in checks.values())),
    }, trades


def main() -> None:
    use_utf8_output()
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--rehearse", action="store_true")
    mode.add_argument("--open", action="store_true")
    args, cfg = parser.parse_args(), load_config()
    c = cfg["nasdaq_holdout"]
    known = json.loads((OUT / f"{c['rule']}.json").read_text(encoding="utf-8"))
    if args.open:
        if RESULT.exists():
            raise SystemExit("holdout นี้เปิดไปแล้ว ห้ามเปิดซ้ำ (spec.md)")
        dirty = subprocess.run(["git", "status", "--porcelain", "--", *REGISTERED], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
        if dirty:
            raise SystemExit(f"ต้อง commit กติกาและโค้ดก่อนเปิด holdout:\n{dirty}")
    cut = pd.Timestamp(cfg["test"]["in_sample_end_utc"], tz="UTC")
    case, signals = window(cfg, c["rule"], c["symbol"], args.open, cut if args.open else None)
    report, trades = judge(case, signals, cfg)
    if report["params_hash"] != known["params_hash"]:
        raise SystemExit("พารามิเตอร์ไม่ตรงกับ trial 53")
    if args.open:
        report["registered_commit"] = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
        report["opened_at_utc"] = datetime.now(timezone.utc).isoformat()
        RESULT.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        trades.to_csv(OUT / "trades_nasdaq_holdout.csv", index=False)
        record_holdout_run(case.bt, "nasdaq_ibs", c["symbol"], report["params_hash"], {"trades": report["pooled"]["trades"], "profit_factor": report["pooled"]["pf"]})
    else:
        expected = known["per_symbol"][c["symbol"]]
        same = all(report["pooled"][k] == expected[k] for k in ("trades", "win", "net_r", "pf"))
        start = pd.Timestamp(REHEARSAL_START, tz="UTC")
        sliced, sliced_signals = window(cfg, c["rule"], c["symbol"], False, start)
        part, cut_trades = judge(sliced, sliced_signals, cfg)
        cols = ["entry_time", "exit_time", "stop_distance", "gross_r"]
        after = trades.loc[trades["entry_time"] >= start, cols].reset_index(drop=True)
        # ช่วงที่ตัดแล้วเริ่มแบบไม่มีไม้ค้าง จึงอาจเข้าเพิ่มได้ระหว่างที่รอบเต็มยังถือไม้คร่อมวันตัด นอกนั้นต้องตรงกันทุกไม้
        held_until = trades.loc[(trades["entry_time"] < start) & (trades["exit_time"] >= start), "exit_time"].max()
        extra = ~cut_trades["entry_time"].isin(after["entry_time"])
        matches = cut_trades.loc[~extra, cols].reset_index(drop=True).equals(after) and bool((cut_trades.loc[extra, "entry_time"] < held_until).all())
        print("ซ้อมการตัดช่วงตั้งแต่", REHEARSAL_START, ":", "ไม้ตรงกัน" if matches else "ไม้ไม่ตรงกัน", len(after), "+ เข้าเพิ่มต้นช่วง", int(extra.sum()),
              "| ราคากลาง x swap", sliced.costs.swap_long_points, "| engine diff", f"{part['engine_difference_r']:.1e}", "| p", part["random"]["p_value"])
        print("ซ้อมกับ in-sample:", "ตรงกับผล trial 53" if same else f"ไม่ตรง! คาดไว้ {expected}")
    print(json.dumps({k: v for k, v in report.items() if k != "months"} | {"months": {k: v for k, v in report["months"].items() if k != "by_month"}}, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
