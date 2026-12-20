"""H4 bar 単位の約定シミュレーション。
- signal は bar t の終値時点の判断 → 約定は bar t+1 の始値
- bar の価格は bid。買いは ask = bid + spread で約定し、買い決済は bid、売り決済は ask
- stop は bar 内で触れたら発動（同一 bar 内の高値/安値の順序は不利側に倒す）。始値が stop を越えていれば始値で約定（ギャップ）
- 損益は R（初期 stop 距離に対する倍率）で返す。ポジションサイズに依存しない"""
import numpy as np
import pandas as pd

from .costs import Costs, rollover_charges

REASON_STOP = "stop"
REASON_SIGNAL = "signal"
REASON_END = "end_of_data"
LONG, SHORT = 1, -1

TRADE_COLUMNS = [
    "entry_time", "exit_time", "side", "entry_price", "exit_price", "stop_distance",
    "gross_r", "cost_r", "net_r", "swap_charges", "exit_reason", "bars_held", "entry_reason",
]


def blackout_mask(times: pd.Series, windows: list[tuple[pd.Timestamp, pd.Timestamp]]) -> np.ndarray:
    """bar の始値時刻が blackout 窓に入っていれば True。"""
    mask = np.zeros(len(times), dtype=bool)
    for start, end in windows:
        mask |= ((times >= start) & (times <= end)).to_numpy()
    return mask


def run_backtest(h4: pd.DataFrame, signals: pd.DataFrame, costs: Costs, blocked: np.ndarray) -> pd.DataFrame:
    """h4 と signals は同じ行数・同じ順序。blocked[i] が True の bar では新規エントリーしない。"""
    o, h, l, c = (h4[col].to_numpy(float) for col in ("open", "high", "low", "close"))
    spr = h4["spread"].to_numpy(float) * costs.point * costs.spread_multiplier
    times = list(h4["time"])
    enter_long = signals["enter_long"].to_numpy(bool)
    enter_short = signals["enter_short"].to_numpy(bool)
    exit_long = signals["exit_long"].to_numpy(bool)
    exit_short = signals["exit_short"].to_numpy(bool)
    stop_dist = signals["stop_distance"].to_numpy(float)
    reasons = signals["entry_reason"].to_numpy(object)

    trades: list[dict] = []
    pos: dict | None = None
    pending_entry: tuple[int, float, str] | None = None
    pending_exit = False

    def close_position(i: int, exit_fill: float, exit_ref: float, reason: str) -> None:
        nonlocal pos
        side = pos["side"]
        charges = rollover_charges(pos["entry_time"], times[i], costs)
        swap_points = costs.swap_long_points if side == LONG else costs.swap_short_points
        swap_price = swap_points * costs.point * costs.swap_multiplier * charges
        commission = costs.commission_points * costs.point
        pnl = (exit_fill - pos["entry_fill"]) * side + swap_price - commission
        gross = (exit_ref - pos["entry_ref"]) * side
        sd = pos["stop_distance"]
        trades.append(
            {
                "entry_time": pos["entry_time"], "exit_time": times[i], "side": side,
                "entry_price": pos["entry_fill"], "exit_price": exit_fill, "stop_distance": sd,
                "gross_r": gross / sd, "cost_r": (gross - pnl) / sd, "net_r": pnl / sd,
                "swap_charges": charges, "exit_reason": reason, "bars_held": i - pos["entry_index"],
                "entry_reason": pos["entry_reason"],
            }
        )
        pos = None

    for i in range(len(h4)):
        slip = costs.slippage_spread_multiple * spr[i]

        # 1) シグナル決済は始値で
        if pos is not None and pending_exit:
            if pos["side"] == LONG:
                close_position(i, o[i] - slip, o[i], REASON_SIGNAL)
            else:
                close_position(i, o[i] + spr[i] + slip, o[i], REASON_SIGNAL)
        pending_exit = False

        # 2) エントリーは始値で（blackout 中は見送り）
        if pos is None and pending_entry is not None and not blocked[i]:
            side, sd, why = pending_entry
            fill = o[i] + spr[i] + slip if side == LONG else o[i] - slip
            pos = {
                "side": side, "entry_fill": fill, "entry_ref": o[i], "stop_distance": sd,
                "stop_price": fill - sd if side == LONG else fill + sd,
                "entry_time": times[i], "entry_index": i, "entry_reason": why,
            }
        pending_entry = None

        # 3) stop 判定（エントリー bar 自身も含む）
        if pos is not None:
            stop_slip = costs.stop_slippage_spread_multiple * spr[i]
            if pos["side"] == LONG and l[i] <= pos["stop_price"]:
                level = min(o[i], pos["stop_price"])
                close_position(i, level - stop_slip, level, REASON_STOP)
            elif pos["side"] == SHORT and h[i] + spr[i] >= pos["stop_price"]:
                level = max(o[i] + spr[i], pos["stop_price"])
                close_position(i, level + stop_slip, level - spr[i], REASON_STOP)

        # 4) bar 終値時点の判断（約定は次の bar）
        if pos is None:
            if enter_long[i]:
                pending_entry = (LONG, stop_dist[i], reasons[i])
            elif enter_short[i]:
                pending_entry = (SHORT, stop_dist[i], reasons[i])
        elif (pos["side"] == LONG and exit_long[i]) or (pos["side"] == SHORT and exit_short[i]):
            pending_exit = True

    if pos is not None:
        last = len(h4) - 1
        slip = costs.slippage_spread_multiple * spr[last]
        if pos["side"] == LONG:
            close_position(last, c[last] - slip, c[last], REASON_END)
        else:
            close_position(last, c[last] + spr[last] + slip, c[last], REASON_END)

    return pd.DataFrame(trades, columns=TRADE_COLUMNS)
