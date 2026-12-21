"""bar 単位の約定シミュレーション（swing / day trading 共通）。
- signal は bar t の終値時点の判断。既定は bar t+1 の始値で約定（market）。stop / limit 注文は有効期間内に価格が触れたら約定
- bar の価格は bid。買いは ask = bid + spread で約定し、買い決済は bid、売り決済は ask
- stop は bar 内で触れたら発動（同一 bar 内の高値/安値の順序は不利側に倒す。stop と利確が同じ bar なら stop を優先）。
  始値が stop を越えていれば始値で約定（ギャップ）
- limit 注文は価格を spread の一定倍だけ『突き抜けた』ときだけ約定（触れただけでは約定しない）。
  limit で入った bar 自身では利確判定しない（先に上がってから戻ったのか順序が分からないため）
- 損益は R（実際の初期リスク = |約定価格 - stop 価格| に対する倍率）で返す。ポジションサイズに依存しない
- flat[i] が True の bar は、始値で全決済し保留注文も取り消す（日中の強制決済・指標前の撤退）
- max_hold_bars 列があれば、約定 bar から数えてその本数後の bar の始値で時間決済する（reason = "time"）
- max_stop_distance を超える stop_distance のシグナルは見送る（最小ロットでも許容リスクを超えるため）。
  min_stop_distance を下回るものも見送る（risk-manager の『stop は spread の N 倍以上』と同じ。件数は trades.attrs）"""
import numpy as np
import pandas as pd

from .costs import Costs, rollover_charges

REASON_STOP = "stop"
REASON_TARGET = "target"
REASON_SIGNAL = "signal"
REASON_FLAT = "flat"
REASON_TIME = "time"
REASON_END = "end_of_data"
LONG, SHORT = 1, -1
MARKET, STOP, LIMIT = "market", "stop", "limit"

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


def _column(signals: pd.DataFrame, name: str, default, dtype) -> np.ndarray:
    if name in signals.columns:
        return signals[name].to_numpy(dtype)
    return np.full(len(signals), default, dtype=dtype)


def run_backtest(
    h4: pd.DataFrame,
    signals: pd.DataFrame,
    costs: Costs,
    blocked: np.ndarray,
    flat: np.ndarray | None = None,
    max_stop_distance: float | None = None,
    limit_penetration_spread_multiple: float = 0.0,
    min_stop_distance: float | None = None,
) -> pd.DataFrame:
    """h4 と signals は同じ行数・同じ順序。blocked[i] の bar では新規エントリーしない。"""
    n = len(h4)
    o, h, l, c = (h4[col].to_numpy(float) for col in ("open", "high", "low", "close"))
    spr = h4["spread"].to_numpy(float) * costs.point * costs.spread_multiplier
    times = list(h4["time"])
    flat = np.zeros(n, dtype=bool) if flat is None else flat

    enter_long = signals["enter_long"].to_numpy(bool)
    enter_short = signals["enter_short"].to_numpy(bool)
    exit_long = signals["exit_long"].to_numpy(bool)
    exit_short = signals["exit_short"].to_numpy(bool)
    stop_dist = signals["stop_distance"].to_numpy(float)
    reasons = signals["entry_reason"].to_numpy(object)
    entry_type = _column(signals, "entry_type", MARKET, object)
    entry_level = _column(signals, "entry_price", np.nan, float)
    expiry = _column(signals, "entry_expiry_bars", 1, float)
    tp_dist = _column(signals, "take_profit_distance", np.nan, float)
    stop_abs = _column(signals, "stop_price", np.nan, float)
    max_hold = _column(signals, "max_hold_bars", np.nan, float)

    trades: list[dict] = []
    pos: dict | None = None
    pending: dict | None = None
    pending_exit = False
    skipped_min_lot = 0
    skipped_too_tight = 0
    skipped_stop_side = 0

    def close_position(i: int, exit_fill: float, exit_ref: float, reason: str) -> None:
        nonlocal pos
        side = pos["side"]
        charges = rollover_charges(pos["entry_time"], times[i], costs)
        swap_points = costs.swap_long_points if side == LONG else costs.swap_short_points
        swap_price = swap_points * costs.point * costs.swap_multiplier * charges
        commission = costs.commission_points * costs.point
        pnl = (exit_fill - pos["entry_fill"]) * side + swap_price - commission
        gross = (exit_ref - pos["entry_ref"]) * side
        risk = pos["risk"]
        trades.append(
            {
                "entry_time": pos["entry_time"], "exit_time": times[i], "side": side,
                "entry_price": pos["entry_fill"], "exit_price": exit_fill, "stop_distance": risk,
                "gross_r": gross / risk, "cost_r": (gross - pnl) / risk, "net_r": pnl / risk,
                "swap_charges": charges, "exit_reason": reason, "bars_held": i - pos["entry_index"],
                "entry_reason": pos["entry_reason"],
            }
        )
        pos = None

    def market_close(i: int, reason: str) -> None:
        slip = costs.slippage_spread_multiple * spr[i]
        if pos["side"] == LONG:
            close_position(i, o[i] - slip, o[i], reason)
        else:
            close_position(i, o[i] + spr[i] + slip, o[i], reason)

    def try_fill(i: int, p: dict) -> tuple[float, float] | None:
        """pending が bar i で約定するなら (約定価格, bid 基準の価格) を返す。"""
        slip = costs.slippage_spread_multiple * spr[i]
        side, level = p["side"], p["level"]
        if p["type"] == MARKET:
            return (o[i] + spr[i] + slip, o[i]) if side == LONG else (o[i] - slip, o[i])
        pen = limit_penetration_spread_multiple * spr[i]
        if p["type"] == STOP:
            if side == LONG and h[i] + spr[i] >= level:
                ask = max(level, o[i] + spr[i])
                return ask + slip, ask - spr[i]
            if side == SHORT and l[i] <= level:
                bid = min(level, o[i])
                return bid - slip, bid
        else:  # LIMIT
            if side == LONG and l[i] + spr[i] <= level - pen:
                ask = min(level, o[i] + spr[i])
                return ask, ask - spr[i]
            if side == SHORT and h[i] >= level + pen:
                bid = max(level, o[i])
                return bid, bid
        return None

    for i in range(n):
        # 0) 強制決済（日中の終わり・指標前）。保留注文も取り消す
        if flat[i]:
            if pos is not None:
                market_close(i, REASON_FLAT)
            pending = None
            pending_exit = False

        # 1) シグナル決済は始値で
        if pos is not None and pending_exit:
            market_close(i, REASON_SIGNAL)
        pending_exit = False
        if pos is not None and pos["max_hold"] is not None and i - pos["entry_index"] >= pos["max_hold"]:
            market_close(i, REASON_TIME)

        # 2) 保留注文の約定判定（blackout 中は取り消し）
        entered_by_limit = False
        if pending is not None:
            if blocked[i] or flat[i] or i > pending["last_bar"]:
                pending = None
            elif pos is None:
                fill = try_fill(i, pending)
                if fill is not None:
                    fill_price, ref = fill
                    p, side = pending, pending["side"]
                    base = fill_price if p["type"] == MARKET else p["level"]
                    stop_price = p["stop_price"] if np.isfinite(p["stop_price"]) else base - side * p["stop_distance"]
                    risk = (fill_price - stop_price) * side
                    if risk <= 0:  # すでに stop の外側で約定してしまう
                        skipped_stop_side += 1
                    else:
                        pos = {
                            "side": side, "entry_fill": fill_price, "entry_ref": ref, "risk": risk,
                            "stop_price": stop_price, "entry_time": times[i], "entry_index": i,
                            "entry_reason": p["reason"], "max_hold": p["max_hold"] if np.isfinite(p["max_hold"]) else None, "tp_ok_from": i + 1 if p["type"] == LIMIT else i,
                            "tp_price": base + side * p["tp_distance"] if np.isfinite(p["tp_distance"]) else None,
                        }
                        entered_by_limit = p["type"] == LIMIT
                    pending = None
            if pending is not None and pending["type"] == MARKET:
                pending = None  # market は 1 bar だけ有効

        # 3) stop / 利確判定（エントリー bar 自身も含む。両方触れたら stop 優先）
        if pos is not None:
            stop_slip = costs.stop_slippage_spread_multiple * spr[i]
            side = pos["side"]
            if side == LONG and l[i] <= pos["stop_price"]:
                level = min(o[i], pos["stop_price"])
                close_position(i, level - stop_slip, level, REASON_STOP)
            elif side == SHORT and h[i] + spr[i] >= pos["stop_price"]:
                level = max(o[i] + spr[i], pos["stop_price"])
                close_position(i, level + stop_slip, level - spr[i], REASON_STOP)
            elif pos["tp_price"] is not None and i >= pos["tp_ok_from"] and not entered_by_limit:
                tp = pos["tp_price"]
                if side == LONG and h[i] >= tp:
                    fill = max(tp, o[i])
                    close_position(i, fill, fill, REASON_TARGET)
                elif side == SHORT and l[i] + spr[i] <= tp:
                    fill = min(tp, o[i] + spr[i])
                    close_position(i, fill, fill - spr[i], REASON_TARGET)

        # 4) bar 終値時点の判断（約定は次の bar 以降）
        if pos is None:
            side = 1 if enter_long[i] else -1 if enter_short[i] else 0
            if side:
                if max_stop_distance is not None and stop_dist[i] > max_stop_distance:
                    skipped_min_lot += 1
                elif min_stop_distance is not None and stop_dist[i] < min_stop_distance:
                    skipped_too_tight += 1
                else:
                    kind = entry_type[i]
                    pending = {
                        "side": side, "type": kind, "level": entry_level[i], "stop_distance": stop_dist[i],
                        "stop_price": stop_abs[i], "tp_distance": tp_dist[i], "reason": reasons[i], "max_hold": max_hold[i],
                        "last_bar": i + (int(expiry[i]) if kind != MARKET else 1),
                    }
        elif (pos["side"] == LONG and exit_long[i]) or (pos["side"] == SHORT and exit_short[i]):
            pending_exit = True

    if pos is not None:
        last = n - 1
        slip = costs.slippage_spread_multiple * spr[last]
        if pos["side"] == LONG:
            close_position(last, c[last] - slip, c[last], REASON_END)
        else:
            close_position(last, c[last] + spr[last] + slip, c[last], REASON_END)

    result = pd.DataFrame(trades, columns=TRADE_COLUMNS)
    result.attrs["skipped_min_lot"] = skipped_min_lot
    result.attrs["skipped_too_tight"] = skipped_too_tight
    result.attrs["skipped_stop_side"] = skipped_stop_side
    return result
