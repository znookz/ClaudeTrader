"""trial 56: กติกา index_dip กับราคาปิดดัชนีย้อนหลังจาก FRED (spec.md)

python -m backtests.winrate_lab.history"""
import json
from datetime import date

import numpy as np
import pandas as pd

from backtests.winrate_lab.fetch import load_config
from backtests.winrate_lab.run import OUT, stats
from tools.analysis.indicators import rsi
from tools.console import use_utf8_output
from tools.news import fred
from tools.news.config import load_events_config
from tools.strategy.loader import load_params

DAYS_PER_YEAR = 365
SLICES = 5


def trades_of(close: pd.Series, p: dict, h: dict, delay: int = 0) -> tuple[pd.DataFrame, np.ndarray]:
    """(รายการไม้ ผลเป็น % ของราคา, แท่งที่เข้าได้)"""
    c, n = close.to_numpy(float), len(close)
    up = (close > close.rolling(p["trend_sma"]).mean()).to_numpy()
    signal = up & (rsi(close, p["rsi_period"]) < p["rsi_low"]).to_numpy()
    leave = (close > close.rolling(p["exit_sma"]).mean()).to_numpy()
    rows, i = [], 0
    while i < n:
        if not signal[i]:
            i += 1
            continue
        j = i + 1
        while j < n and not leave[j] and j - i < h["max_hold_days"]:
            j += 1
        if j + delay >= n:
            break
        rows.append((i + delay, j + delay))
        i = j
    t = pd.DataFrame(rows, columns=["entry", "exit"])
    t["net"] = net_return(close, c, t["entry"].to_numpy(), t["exit"].to_numpy(), h)
    t["gross"] = (c[t["exit"]] / c[t["entry"]] - 1) * 100
    t["time"] = close.index[t["entry"]]
    return t, np.flatnonzero(up)


def net_return(close, c, entry, exit_, h) -> np.ndarray:
    days = np.asarray((close.index[exit_] - close.index[entry]).days, float)
    return (c[exit_] / c[entry] - 1) * 100 - h["round_trip_bp"] / 100 - h["financing_annual_pct"] * days / DAYS_PER_YEAR


def main() -> None:
    use_utf8_output()
    cfg = load_config()
    h, crit, p = cfg["history"], cfg["criteria"], load_params("index_dip")
    rng, report, pooled_random = np.random.default_rng(cfg["test"]["seed"]), {"series": {}, "delayed_one_day": {}}, []
    all_trades = []
    for name in h["series"]:
        obs = [o for o in fred.series_observations(load_events_config(), name, date.fromisoformat(h["start"])) if o[0] <= date.fromisoformat(h["end"])]
        close = pd.Series([v for _, v in obs], index=pd.DatetimeIndex([d for d, _ in obs]))
        t, eligible = trades_of(close, p, h)
        hold = (t["exit"] - t["entry"]).to_numpy()
        eligible = eligible[eligible + hold.max() < len(close)]
        pick = rng.choice(eligible, (h["random_runs"], len(t)))
        pooled_random.append(net_return(close, close.to_numpy(float), pick.ravel(), (pick + rng.choice(hold, pick.shape)).ravel(), h).reshape(pick.shape))
        report["series"][name] = {"days": len(close), "first": str(close.index[0].date()), "last": str(close.index[-1].date()), **stats(t["net"]), "gross_mean": round(float(t["gross"].mean()), 3),
                                  "avg_hold_days": round(float(hold.mean()), 1), "worst_trade": round(float(t["net"].min()), 2), "random_mean": round(float(pooled_random[-1].mean()), 4)}
        report["delayed_one_day"][name] = stats(trades_of(close, p, h, delay=1)[0]["net"])
        all_trades.append(t.assign(series=name))
    trades = pd.concat(all_trades).sort_values("time")
    total, rand = stats(trades["net"]), np.concatenate(pooled_random, axis=1).mean(axis=1)
    p_value = (1 + int((rand >= trades["net"].mean()).sum())) / (len(rand) + 1)
    edges = pd.date_range(trades["time"].min(), pd.Timestamp(h["end"]), periods=SLICES + 1)
    slices = [round(float(trades.loc[(trades["time"] >= a) & (trades["time"] < b), "net"].sum()), 2) for a, b in zip(edges, edges[1:])]
    checks = {
        "trades": (total["trades"], total["trades"] >= crit["min_trades"]), "win rate": (total["win"], total["win"] >= crit["min_win_rate"]),
        "profit factor": (total["pf"], total["pf"] >= crit["min_profit_factor"]), "random p": (round(p_value, 4), p_value <= h["max_random_p"]),
        "both indices positive": ([s["net_r"] for s in report["series"].values()], all(s["net_r"] > 0 for s in report["series"].values())),
        "positive slices": (slices, sum(s > 0 for s in slices) >= 0.6 * SLICES),
    }
    report |= {"unit": "net_r, mean_r, avg_win and avg_loss are percent of price here", "pooled": total, "random": {"mean": round(float(rand.mean()), 4), "p95": round(float(np.percentile(rand, 95)), 4), "p_value": round(p_value, 4)},
               "checks": {k: {"value": v, "pass": bool(ok)} for k, (v, ok) in checks.items()}, "passed": all(ok for _, ok in checks.values())}
    (OUT / "index_dip_history.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
