"""ランダム・ベースライン（permutation 的な検定）。
戦略と同じ『リスク構造』（トレード数・売買比率・stop 距離の分布・利確倍率または保有期間・約定コスト・
時間帯/ニュースの制約）で、エントリーのタイミングだけをランダムにした場合の成績分布を作り、
戦略の期待値がその分布のどこにあるか（p 値）を出す。
p が大きい = 戦略の成績は『運（相場のドリフト + 同じ損益構造）』と区別できない。
限界: stop 距離は戦略の実績分布からの抽選で、その時点のボラティリティには合わせていない。"""
import numpy as np
import pandas as pd

from .engine import run_backtest

RANDOM_REASON = "random baseline"
DEFAULT_PERCENTILES = (5, 95)


def build_random_signals(
    n_bars: int, times: pd.Series, eligible: np.ndarray, n_trades: int, long_share: float,
    stops: np.ndarray, holds: np.ndarray | None, tp_multiple: float | None, rng: np.random.Generator,
    max_hold_bars: float | None = None,
) -> pd.DataFrame:
    """eligible（bar 番号）から n_trades 個をランダムに選び、同じ構造のシグナルを作る。"""
    idx = np.sort(rng.choice(eligible, size=n_trades, replace=False))
    is_long = rng.random(n_trades) < long_share
    stop_distance = np.full(n_bars, np.nan)
    stop_distance[idx] = rng.choice(stops, n_trades)

    enter_long, enter_short = np.zeros(n_bars, bool), np.zeros(n_bars, bool)
    enter_long[idx[is_long]] = True
    enter_short[idx[~is_long]] = True

    exit_long, exit_short = np.zeros(n_bars, bool), np.zeros(n_bars, bool)
    if tp_multiple is None and holds is not None:  # 戦略に利確がないなら、実績の保有期間で時間決済する
        leave = np.minimum(idx + rng.choice(holds, n_trades), n_bars - 1)
        exit_long[leave[is_long]] = True
        exit_short[leave[~is_long]] = True

    reasons = np.full(n_bars, "", dtype=object)
    reasons[idx] = RANDOM_REASON
    return pd.DataFrame({
        "time": times, "enter_long": enter_long, "enter_short": enter_short,
        "exit_long": exit_long, "exit_short": exit_short, "stop_distance": stop_distance, "entry_reason": reasons,
        "take_profit_distance": stop_distance * tp_multiple if tp_multiple is not None else np.nan,
        # 戦略に時間決済があるなら、ランダム側にも同じ保有上限を付ける（そうでないと保有が長くなり比較が不公平）
        "max_hold_bars": np.where(np.isfinite(stop_distance), max_hold_bars, np.nan) if max_hold_bars is not None else np.nan,
    })


def _stats(net_r: np.ndarray) -> tuple[float, float, float | None]:
    wins, losses = net_r[net_r > 0].sum(), -net_r[net_r < 0].sum()
    return float(net_r.mean()), float(net_r.sum()), float(wins / losses) if losses > 0 else None


def random_baseline(
    h4: pd.DataFrame, signals: pd.DataFrame, strategy_trades: pd.DataFrame, costs, sim, lo: int, hi: int,
    entry_mask: np.ndarray, runs: int, seed: int, min_trades: int,
) -> dict:
    """[lo, hi) の区間で、戦略の trades と同じ構造のランダム戦略を runs 回走らせて比較する。"""
    n = len(strategy_trades)
    if n < min_trades:
        return {"skipped": f"トレード数 {n} < {min_trades}（比較できない）"}

    window = h4.iloc[lo:hi].reset_index(drop=True)
    first = int(window["time"].searchsorted(strategy_trades["entry_time"].min()))
    eligible = np.flatnonzero(entry_mask[lo:hi])
    eligible = eligible[eligible >= first]  # 指標の warm-up 前は戦略も取引できない
    if len(eligible) < n:
        return {"skipped": f"取引可能な bar {len(eligible)} < トレード数 {n}"}

    stops = strategy_trades["stop_distance"].to_numpy(float)
    holds = np.maximum(strategy_trades["bars_held"].to_numpy(int), 1)
    long_share = float((strategy_trades["side"] == 1).mean())
    tp_multiple = None
    if "take_profit_distance" in signals.columns:
        entries = signals[signals["enter_long"] | signals["enter_short"]]
        ratio = (entries["take_profit_distance"] / entries["stop_distance"]).dropna()
        tp_multiple = float(ratio.median()) if len(ratio) else None

    max_hold_bars = None
    if "max_hold_bars" in signals.columns:
        entries = signals[signals["enter_long"] | signals["enter_short"]]["max_hold_bars"].dropna()
        max_hold_bars = float(entries.median()) if len(entries) else None

    rng = np.random.default_rng(seed)
    expectancy, total, factor, counts = [], [], [], []
    for _ in range(runs):
        sig = build_random_signals(len(window), window["time"], eligible, n, long_share, stops, holds, tp_multiple, rng, max_hold_bars)
        trades = run_backtest(
            window, sig, costs, sim.blocked[lo:hi],
            flat=None if sim.flat is None else sim.flat[lo:hi], max_stop_distance=sim.max_stop,
            limit_penetration_spread_multiple=sim.penetration, min_stop_distance=sim.min_stop,
        )
        if len(trades) == 0:
            continue
        e, t, f = _stats(trades["net_r"].to_numpy(float))
        expectancy.append(e), total.append(t), counts.append(len(trades))
        if f is not None:
            factor.append(f)

    if not expectancy:
        return {"skipped": "ランダム戦略が 1 本も約定しなかった"}

    s_exp, s_total, s_pf = _stats(strategy_trades["net_r"].to_numpy(float))
    rand = np.array(expectancy)
    std = float(rand.std(ddof=1)) if len(rand) > 1 else float("nan")
    return {
        "runs": len(rand),
        "strategy": {"trades": n, "expectancy_r": round(s_exp, 4), "total_r": round(s_total, 3), "profit_factor": None if s_pf is None else round(s_pf, 3)},
        "random": {
            "trades_mean": round(float(np.mean(counts)), 1), "expectancy_r_mean": round(float(rand.mean()), 4),
            "expectancy_r_std": round(std, 4),
            "expectancy_r_p05": round(float(np.percentile(rand, DEFAULT_PERCENTILES[0])), 4),
            "expectancy_r_p95": round(float(np.percentile(rand, DEFAULT_PERCENTILES[1])), 4),
            "profit_factor_mean": round(float(np.mean(factor)), 3) if factor else None,
        },
        # 片側 p 値: ランダムの方が戦略以上の期待値を出した割合（+1 は 0 にならないための補正）
        "p_value": round((1 + int((rand >= s_exp).sum())) / (len(rand) + 1), 4),
        "z_score": round((s_exp - float(rand.mean())) / std, 2) if std and std > 0 else None,
        "assumptions": "戦略と同じ件数・売買比率・stop 距離の分布・利確倍率（なければ実績の保有期間）・コスト・時間帯制約。stop 距離はボラに連動させていない",
    }
