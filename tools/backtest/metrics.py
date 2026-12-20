import numpy as np
import pandas as pd

PERCENT = 100


def summarize(trades: pd.DataFrame, risk_per_trade_pct: float) -> dict:
    """R ベースの成績。equity は 1 トレードあたり risk_per_trade_pct を賭ける複利と仮定（目安）。"""
    n = len(trades)
    if n == 0:
        return {"trades": 0}

    net = trades["net_r"].to_numpy(float)
    wins, losses = net[net > 0].sum(), -net[net < 0].sum()
    cum = np.concatenate([[0.0], np.cumsum(net)])
    dd_r = float((np.maximum.accumulate(cum) - cum).max())

    equity, peak, max_dd = 1.0, 1.0, 0.0
    for r in net:
        equity = max(0.0, equity * (1 + risk_per_trade_pct / PERCENT * r))
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak)

    return {
        "trades": n,
        "win_rate": round(float((net > 0).mean()), 3),
        "expectancy_r": round(float(net.mean()), 4),
        "total_r": round(float(net.sum()), 3),
        "profit_factor": round(float(wins / losses), 3) if losses > 0 else None,
        "max_drawdown_r": round(dd_r, 3),
        "max_drawdown_pct": round(max_dd * PERCENT, 2),
        "final_equity_multiple": round(equity, 4),
        "avg_cost_r": round(float(trades["cost_r"].mean()), 4),
        "gross_total_r": round(float(trades["gross_r"].sum()), 3),
        "avg_bars_held": round(float(trades["bars_held"].mean()), 1),
        "stopped_out_share": round(float((trades["exit_reason"] == "stop").mean()), 3),
    }
