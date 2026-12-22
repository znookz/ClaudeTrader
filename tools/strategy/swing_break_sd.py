"""swing_break_sd: swing_break と同じエントリー（H1 スイングのトレンド方向、M15 スイング線の終値ブレイク）。
損切りと利確を supply / demand ゾーンから決める。仕様は strategies/swing_break_sd/spec.md。確定済みの bar だけを使う。"""
import numpy as np
import pandas as pd

from tools.analysis.indicators import atr, pivots

from .swing_break import EMPTY_REASON, LONG, SHORT, _in_session, _trend_on_m15

DEMAND, SUPPLY = 1, -1


def detect_zone(open_: np.ndarray, high: np.ndarray, low: np.ndarray, close: np.ndarray, atr_ref: float, t: int, p: dict):
    """bar t が強い impulse なら、その直前の小さな足（base）から (種類, 下端, 上端) を返す。なければ None。
    bullish impulse の base = demand、bearish impulse の base = supply。"""
    body = close[t] - open_[t]
    if not np.isfinite(atr_ref) or abs(body) < p["impulse_body_atr"] * atr_ref:
        return None
    base = []
    j = t - 1
    while j >= 0 and len(base) < p["base_max_bars"] and abs(close[j] - open_[j]) <= p["base_body_atr"] * atr_ref:
        base.append(j)
        j -= 1
    if not base:
        return None
    return (DEMAND if body > 0 else SUPPLY), float(low[base].min()), float(high[base].max())


def nearest_zone(zones: list[dict], kind: int, price: float):
    """価格の下側にある最も近い demand（上端 < price）、または上側にある最も近い supply（下端 > price）。なければ None。"""
    if kind == DEMAND:
        candidates = [z for z in zones if z["kind"] == DEMAND and z["high"] < price]
        return max(candidates, key=lambda z: z["high"]) if candidates else None
    candidates = [z for z in zones if z["kind"] == SUPPLY and z["low"] > price]
    return min(candidates, key=lambda z: z["low"]) if candidates else None


def generate_swing_break_sd_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict, diag: dict | None = None) -> pd.DataFrame:
    p = params
    n = len(m15)
    open_, high, low, close = (m15[c].to_numpy(float) for c in ("open", "high", "low", "close"))
    a = atr(m15, p["atr_period"]).to_numpy()
    in_session = _in_session(m15, p)
    if p.get("htf_trend", True):
        up, down = _trend_on_m15(h1, m15, p)
    else:
        up, down = np.ones(n, bool), np.ones(n, bool)

    w = p["swing_window"]
    highs, lows = pivots(m15, w)
    known_high = {idx + w: (idx, px) for idx, px in highs}
    known_low = {idx + w: (idx, px) for idx, px in lows}

    enter_long, enter_short = np.zeros(n, bool), np.zeros(n, bool)
    stop_distance, stop_price, tp = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    reason = np.full(n, EMPTY_REASON, dtype=object)
    stats = {"breaks": 0, "blocked_by_session_or_trend": 0, "no_zone_for_stop": 0, "stop_out_of_range": 0, "reward_too_small": 0,
             "target_from_zone": 0, "target_capped": 0, "accepted": 0}

    zones: list[dict] = []
    cur_high = cur_low = None
    used: set[tuple[int, int]] = set()
    for t in range(1, n):
        if t in known_high:
            cur_high = known_high[t]
        if t in known_low:
            cur_low = known_low[t]
        # 無効なゾーン（遠い側の端を終値で抜けた / 古い）を捨ててから、この bar が作るゾーンを足す
        zones = [z for z in zones if t - z["t"] <= p["zone_max_age_bars"]
                 and not (z["kind"] == DEMAND and close[t] < z["low"]) and not (z["kind"] == SUPPLY and close[t] > z["high"])]
        found = detect_zone(open_, high, low, close, a[t - 1], t, p)
        if found:
            zones.append({"kind": found[0], "low": found[1], "high": found[2], "t": t})
        if not np.isfinite(a[t]):
            continue
        for side, line in ((LONG, cur_high), (SHORT, cur_low)):
            if line is None or t - line[0] > p["level_max_age_bars"] or (side, line[0]) in used:
                continue
            level = line[1] + side * p["break_buffer_atr"] * a[t]
            if not ((close[t] > level and close[t - 1] <= level) if side == LONG else (close[t] < level and close[t - 1] >= level)):
                continue
            stats["breaks"] += 1
            if not (in_session[t] and (up[t] if side == LONG else down[t])):
                stats["blocked_by_session_or_trend"] += 1
                continue
            same = nearest_zone(zones, DEMAND if side == LONG else SUPPLY, close[t])
            if same is None:
                stats["no_zone_for_stop"] += 1
                continue
            stop = (same["low"] if side == LONG else same["high"]) - side * p["sl_buffer_atr"] * a[t]
            dist = (close[t] - stop) * side
            if not (p["min_stop_atr"] * a[t] <= dist <= p["max_stop_atr"] * a[t]):
                stats["stop_out_of_range"] += 1
                continue
            opposite = nearest_zone(zones, SUPPLY if side == LONG else DEMAND, close[t])
            reward = p["max_rr"] * dist
            target_note = f"TP {p['max_rr']:g}R (ไม่มีโซนใกล้กว่า)"
            if opposite is not None:
                edge = opposite["low"] if side == LONG else opposite["high"]
                zone_reward = (edge - side * p["tp_buffer_atr"] * a[t] - close[t]) * side
                if zone_reward <= reward:
                    reward, target_note = zone_reward, f"TP หน้าโซน {'supply' if side == LONG else 'demand'} {opposite['low']:.2f}-{opposite['high']:.2f}"
                    stats["target_from_zone"] += 1
                else:
                    stats["target_capped"] += 1
            if reward < p["min_rr"] * dist:
                stats["reward_too_small"] += 1
                continue
            used.add((side, line[0]))
            (enter_long if side == LONG else enter_short)[t] = True
            stop_distance[t], stop_price[t], tp[t] = dist, stop, reward
            kind, name, wing, zname = (("ขึ้น", "แนวต้าน swing high", "HH+HL", "demand") if side == LONG else ("ลง", "แนวรับ swing low", "LH+LL", "supply"))
            reason[t] = (f"เบรก{name} {line[1]:.2f} (ปิด M15 {close[t]:.2f}), เทรนด์ H1 {kind} ({wing}) | "
                         f"SL ใต้/เหนือโซน {zname} {same['low']:.2f}-{same['high']:.2f} = {stop:.2f}, {target_note} ({reward / dist:.1f}R)")
            stats["accepted"] += 1
    if diag is not None:
        diag.update(stats)
    zeros = np.zeros(n, bool)
    return pd.DataFrame({
        "time": m15["time"], "enter_long": enter_long, "enter_short": enter_short, "exit_long": zeros, "exit_short": zeros.copy(),
        "stop_distance": stop_distance, "entry_reason": reason, "take_profit_distance": tp, "stop_price": stop_price,
    })
