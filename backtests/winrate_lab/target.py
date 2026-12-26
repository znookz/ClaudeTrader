"""เทียบผล backtest กับเป้าของผู้ใช้: ทุน 1,000 USD ได้อย่างน้อย 100 USD ต่อเดือน · นิยามและเกณฑ์อยู่ใน spec.md

python -m backtests.winrate_lab.target <trial> [<trial> ...]"""
import argparse
import json

import numpy as np
import pandas as pd

from backtests.winrate_lab.fetch import load_config
from backtests.winrate_lab.run import OUT
from tools.console import use_utf8_output


def month_paths(trades: pd.DataFrame, last: pd.Timestamp) -> list[np.ndarray]:
    """net R ของแต่ละไม้เรียงตามเวลาปิด แยกเป็นเดือน เดือนที่ไม่มีไม้เป็น array ว่าง"""
    naive = lambda t: t.dt.tz_convert("UTC").dt.tz_localize(None).dt.to_period("M")
    t = trades.sort_values("exit_time")
    by_month = {k: g.to_numpy(float) for k, g in t.groupby(naive(t["exit_time"]))["net_r"]}
    months = pd.period_range(naive(t["entry_time"]).min(), last.tz_convert("UTC").tz_localize(None).to_period("M"), freq="M")
    return [by_month.get(m, np.array([])) for m in months]


def broken_probability(months: list[np.ndarray], risk_usd: float, cfg: dict, seed: int) -> float:
    """โอกาสที่ทุนเหลือไม่เกินเกณฑ์ภายใน 12 เดือน เมื่อสุ่มหยิบเดือนจริงมาต่อกันและเสี่ยงไม้ละเท่าเดิม"""
    total = np.array([m.sum() for m in months]) * risk_usd
    lowest = np.array([min(0.0, np.cumsum(m).min()) if len(m) else 0.0 for m in months]) * risk_usd
    pick = np.random.default_rng(seed).integers(0, len(months), (cfg["paths"], cfg["horizon_months"]))
    before = np.cumsum(total[pick], axis=1) - total[pick]
    limit = -cfg["capital_usd"] * (1 - cfg["broken_equity_share"])
    return float(((before + lowest[pick]).min(axis=1) <= limit).mean())


def halt_probability(months: list[np.ndarray], risk_usd: float, cfg: dict, drawdown_pct: float, seed: int, paths: int = 2000) -> float:
    """โอกาสที่ทุนลดจากจุดสูงสุดถึงเกณฑ์หยุดเทรดของ risk.toml ภายใน 12 เดือน"""
    rng, hits = np.random.default_rng(seed), 0
    for _ in range(paths):
        r = np.concatenate([months[k] for k in rng.integers(0, len(months), cfg["horizon_months"])])
        equity = cfg["capital_usd"] + np.cumsum(np.concatenate([[0.0], r])) * risk_usd
        hits += bool((equity <= np.maximum.accumulate(equity) * (1 - drawdown_pct / 100)).any())
    return round(hits / paths, 3)


def assess(trades: pd.DataFrame, last: pd.Timestamp, cfg: dict, seed: int, limit_risk_pct: float) -> dict:
    months = month_paths(trades, last)
    monthly = np.array([m.sum() for m in months])
    mean, capital, goal = float(monthly.mean()), cfg["capital_usd"], cfg["monthly_goal_usd"]
    out = {"months": len(months), "mean_month_r": round(mean, 3), "positive_months": round(float((monthly > 0).mean()), 3),
           "usd_per_month_at_risk_limit": round(mean * capital * limit_risk_pct / 100, 2), "min_lot_risk_usd": round(float(trades["min_lot_risk_usd"].median()), 2)}
    if mean <= 0:
        return {**out, "reachable": False, "why": "ขาดทุนโดยเฉลี่ย เพิ่มขนาดไม้ยิ่งขาดทุนมากขึ้น"}
    risk = goal / mean
    broken = broken_probability(months, risk, cfg, seed)
    return {**out, "risk_usd_needed": round(risk, 2), "risk_pct_needed": round(risk / capital * 100, 2), "months_at_goal": round(float((monthly * risk >= goal).mean()), 3),
            "worst_month_usd": round(float(monthly.min()) * risk, 2), "broken_within_12_months": round(broken, 3), "min_lot_fits": bool(out["min_lot_risk_usd"] <= risk),
            "reachable": bool(broken <= cfg["max_broken_probability"] and out["positive_months"] >= cfg["min_positive_month_share"] and out["min_lot_risk_usd"] <= risk)}


def main() -> None:
    from tools.risk.config import load_risk_config
    use_utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("trials", nargs="+")
    cfg, limit = load_config(), load_risk_config()["limits"]["risk_per_trade_pct"]
    for trial in parser.parse_args().trials:
        path = OUT / f"{trial}.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        trades = pd.read_csv(OUT / f"trades_{trial}.csv", parse_dates=["entry_time", "exit_time"])
        report["target"] = assess(trades, pd.Timestamp(report["period"][1]), cfg["target"], cfg["test"]["seed"], limit)
        path.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        print(trial, json.dumps(report["target"], ensure_ascii=False))


if __name__ == "__main__":
    main()
