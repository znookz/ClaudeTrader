"""structure_break_open（trial 25）の holdout 判定。基準は strategies/structure_break_open/spec.md に事前登録済み。
python -m tools.backtest.run structure_break_open XAUUSDm --holdout と同じ区間を、事前登録した基準で判定する。
実行（repo root から）: python -m backtests.screens.open_space_holdout"""
import json
import sys

import numpy as np

from tools.analysis.report import load_validated
from tools.backtest.baseline import build_random_signals
from tools.backtest.config import load_backtest_config
from tools.backtest.costs import build_costs
from tools.backtest.metrics import summarize
from tools.backtest.protocol import build_signals, eligible_entry_mask, load_event_times, make_sim, run_range, sim_config
from tools.data import store
from tools.data.config import REPO_ROOT, data_dir, load_market_config
from tools.news.config import load_events_config
from tools.risk.config import load_risk_config
from tools.strategy.loader import load_params, load_strategy

SYMBOL, STRATEGY, RUNS, REHEARSAL_RUNS = "XAUUSDm", "structure_break_open", 2000, 50


def main(rehearsal: bool) -> None:
    """rehearsal=True は in-sample（既知のデータ）で動作だけを確認する。holdout には触れない。"""
    runs = REHEARSAL_RUNS if rehearsal else RUNS
    market, bt, risk = load_market_config(), load_backtest_config(), load_risk_config()
    base, params = data_dir(market), load_params(STRATEGY)
    h1, m15 = (load_validated(base, SYMBOL, params["timeframes"][k], market)[0] for k in ("direction", "signal"))
    info = json.loads((base / SYMBOL / store.SYMBOL_INFO_FILE).read_text(encoding="utf-8"))
    events = load_event_times(REPO_ROOT / bt["run"]["events_file"], load_events_config())
    costs = build_costs(SYMBOL, info, bt)
    sim = make_sim(m15, info, None, events, sim_config(params, bt), risk, True)
    split = int(len(m15) * bt["run"]["in_sample_fraction"])
    lo, hi = (0, split) if rehearsal else (split, len(m15))
    trades = run_range(m15, build_signals(load_strategy(STRATEGY), params, h1, m15), costs, sim, lo, hi)
    net = trades["net_r"].to_numpy(float)
    m = summarize(trades, risk["limits"]["risk_per_trade_pct"])

    # ランダム基準: 同じ件数・売買比率・stop 分布で、利確なし・stop か引けまで保有（この戦略と同じ出口）
    eligible = np.flatnonzero(eligible_entry_mask(m15, params, sim, params["timeframe_hours"][params["timeframes"]["signal"]])[lo:hi])
    window, rng, rand = m15.iloc[lo:hi].reset_index(drop=True), np.random.default_rng(bt["baseline"]["seed"]), []
    for _ in range(runs):
        sig = build_random_signals(
            len(window), window["time"], eligible, len(net), float((trades["side"] == 1).mean()), trades["stop_distance"].to_numpy(float), None, None, rng)
        full = sig.reindex(range(-lo, len(window))).reset_index(drop=True)  # run_range は全期間の index を前提にする
        for col in ("enter_long", "enter_short", "exit_long", "exit_short"):
            full[col] = full[col].fillna(False).astype(bool)
        rand.append(run_range(m15, full, costs, sim, lo, hi)["net_r"].mean())
    rand = np.array(rand)
    p_value = float((1 + (rand >= net.mean()).sum()) / (1 + runs))
    without_best = float(np.sort(net)[:-1].mean())
    if net.mean() <= 0:
        verdict = "DROP"
    elif m["profit_factor"] >= 1.2 and p_value <= 0.05 and without_best > 0:
        verdict = "SUPPORTED"
    else:
        verdict = "INCONCLUSIVE"
    print(json.dumps({
        "from": str(m15["time"].iloc[lo]), "to": str(m15["time"].iloc[hi - 1]), "rehearsal_in_sample": rehearsal, "verdict": verdict, "metrics": m,
        "std_error_r": round(float(net.std(ddof=1) / np.sqrt(len(net))), 3), "mean_without_best_trade": round(without_best, 3),
        "best_trades": np.round(np.sort(net)[::-1][:5], 2).tolist(), "median_r": round(float(np.median(net)), 3),
        "random_mean_r": round(float(rand.mean()), 4), "p_value": round(p_value, 4),
        "by_side": trades.groupby("side")["net_r"].agg(["count", "sum"]).round(2).to_dict("index"),
        "exits": trades["exit_reason"].value_counts().to_dict(),
    }, indent=1))


if __name__ == "__main__":
    main("--rehearsal" in sys.argv)
