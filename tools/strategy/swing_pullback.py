"""swing_pullback: H4 と H1 のスイング構造が同じ向きのとき、M15 の直近スイング安値（上昇）/ 高値（下降）への押しを limit で待つ。
仕様は strategies/swing_pullback/spec.md。d1 引数 = H1（H4 は H1 から作る）、h4 引数 = M15（シグナル）。確定済みの bar だけを使う。"""
import numpy as np
import pandas as pd

from tools.analysis.indicators import atr, pivots

from .base import ENTRY_LIMIT
from .mtf import attach_closed_bars
from .session import minutes_of_day, parse_hhmm
from .swing_break import EMPTY_REASON, LONG, SHORT, swing_trend

H4_HOURS = 4


def h4_from_h1(h1: pd.DataFrame) -> pd.DataFrame:
    """H1 を 4 本ずつ（00/04/08/12/16/20 UTC 始まり）にまとめる。4 本そろわない H4 は捨てる。"""
    grouped = h1.set_index("time").resample("4h", origin="epoch")
    out = grouped.agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    out["n"] = grouped["close"].count()
    return out[out["n"] == H4_HOURS].drop(columns="n").reset_index()


def combined_trend(h1: pd.DataFrame, m15: pd.DataFrame, p: dict) -> tuple[np.ndarray, np.ndarray]:
    """各 M15 bar の終値時点で確定している H4 と H1 のスイング構造が両方上昇 / 両方下降かを返す。"""
    h4 = h4_from_h1(h1)
    hours = p["timeframe_hours"]
    cols = {}
    for name, frame, window, tf_hours in (("h1", h1, p["h1_swing_window"], hours["H1"]), ("h4", h4, p["h4_swing_window"], H4_HOURS)):
        up, down = swing_trend(frame, window)
        aligned = attach_closed_bars(
            m15, frame[["time"]].assign(**{f"{name}_up": up, f"{name}_down": down}), hours[p["timeframes"]["signal"]], tf_hours, [f"{name}_up", f"{name}_down"]
        )
        cols[f"{name}_up"] = (aligned[f"{name}_up"] == True).to_numpy()  # noqa: E712 (NaN は False)
        cols[f"{name}_down"] = (aligned[f"{name}_down"] == True).to_numpy()  # noqa: E712
    return cols["h1_up"] & cols["h4_up"], cols["h1_down"] & cols["h4_down"]


def generate_swing_pullback_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict, diag: dict | None = None) -> pd.DataFrame:
    p = params
    n = len(m15)
    close = m15["close"].to_numpy(float)
    a = atr(m15, p["atr_period"]).to_numpy()
    hours, frames, session = p["timeframe_hours"], p["timeframes"], p["intraday"]
    close_minute = minutes_of_day(m15["time"] + pd.Timedelta(hours=hours[frames["signal"]]))
    in_session = ((close_minute >= parse_hhmm(session["session_start_utc"])) & (close_minute <= parse_hhmm(session["last_entry_utc"]))).to_numpy()
    up, down = combined_trend(h1, m15, p)

    w = p["swing_window"]
    highs, lows = pivots(m15, w)
    known_high = {idx + w: (idx, px) for idx, px in highs}
    known_low = {idx + w: (idx, px) for idx, px in lows}

    enter_long, enter_short = np.zeros(n, bool), np.zeros(n, bool)
    entry_price, stop_distance, stop_price, tp = (np.full(n, np.nan) for _ in range(4))
    reason = np.full(n, EMPTY_REASON, dtype=object)
    stats = {"candidates": 0, "blocked_by_session_or_trend": 0, "pullback_out_of_range": 0, "target_swing": 0, "target_fallback": 0, "accepted": 0}

    cur_high = cur_low = None
    used: set[tuple[int, int]] = set()
    for t in range(1, n):
        if t in known_high:
            cur_high = known_high[t]
        if t in known_low:
            cur_low = known_low[t]
        if not np.isfinite(a[t]):
            continue
        for side, level_pt, target_pt in ((LONG, cur_low, cur_high), (SHORT, cur_high, cur_low)):
            if level_pt is None or t - level_pt[0] > p["level_max_age_bars"] or (side, level_pt[0]) in used:
                continue
            level = level_pt[1]
            pullback = (close[t] - level) * side / a[t]
            if pullback <= 0:
                continue
            stats["candidates"] += 1
            if not (in_session[t] and (up[t] if side == LONG else down[t])):
                stats["blocked_by_session_or_trend"] += 1
                continue
            if not (p["min_pullback_atr"] <= pullback <= p["max_pullback_atr"]):
                stats["pullback_out_of_range"] += 1
                continue
            risk = p["sl_buffer_atr"] * a[t]
            stop = level - side * risk
            reward = p["fallback_rr"] * risk
            target_note = f"TP {p['fallback_rr']:g}R"
            if target_pt is not None and (target_pt[1] - level) * side > 0:
                swing_reward = (target_pt[1] - level) * side
                if swing_reward >= p["min_rr"] * risk:
                    reward, target_note = min(swing_reward, p["max_rr"] * risk), f"TP swing {'high' if side == LONG else 'low'} {target_pt[1]:.2f}"
                    stats["target_swing"] += 1
            if target_note.startswith("TP ") and "swing" not in target_note:
                stats["target_fallback"] += 1
            used.add((side, level_pt[0]))
            (enter_long if side == LONG else enter_short)[t] = True
            entry_price[t], stop_distance[t], stop_price[t], tp[t] = level, risk, stop, reward
            kind, name, swing = ("ขึ้น", "ซื้อ", "swing low") if side == LONG else ("ลง", "ขาย", "swing high")
            reason[t] = (f"เทรนด์ H4+H1 {kind}, รอ{name}ที่ {swing} M15 {level:.2f} (ราคาย่อ/เด้งมา {pullback:.1f}×ATR) | "
                         f"SL {stop:.2f} ({p['sl_buffer_atr']:g}×ATR), {target_note} ({reward / risk:.1f}R)")
            stats["accepted"] += 1
    if diag is not None:
        diag.update(stats)
    zeros = np.zeros(n, bool)
    return pd.DataFrame({
        "time": m15["time"], "enter_long": enter_long, "enter_short": enter_short, "exit_long": zeros, "exit_short": zeros.copy(),
        "stop_distance": stop_distance, "entry_reason": reason, "entry_type": np.full(n, ENTRY_LIMIT, dtype=object), "entry_price": entry_price,
        "entry_expiry_bars": np.full(n, float(p["limit_expiry_bars"])), "take_profit_distance": tp, "stop_price": stop_price,
    })
