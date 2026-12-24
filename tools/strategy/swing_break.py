"""swing_break: H1 のスイング構造でトレンドを判定し、M15 の直近スイング高値/安値（水平線）を終値でブレイクしたら成行で入る。
仕様と定義は strategies/swing_break/spec.md。d1 引数 = H1（トレンド）、h4 引数 = M15（シグナル）。確定済みの bar だけを使う。"""
import numpy as np
import pandas as pd

from tools.analysis.indicators import atr, pivots

from .mtf import attach_closed_bars
from .session import minutes_of_day, parse_hhmm

LONG, SHORT = 1, -1
EMPTY_REASON = ""
H1_UP, H1_DOWN = "h1_swing_up", "h1_swing_down"


def swing_trend(h1: pd.DataFrame, window: int) -> tuple[np.ndarray, np.ndarray]:
    """H1 の各 bar の終値時点で確定している直近 2 つのスイング高値・安値から (上昇, 下降) を返す。
    上昇 = 高値も安値も切り上がり（HH + HL）、下降 = 両方切り下がり（LH + LL）。スイングは window 本後に確定する。"""
    highs, lows = pivots(h1, window)
    known_high = {idx + window: px for idx, px in highs}
    known_low = {idx + window: px for idx, px in lows}
    n = len(h1)
    up, down = np.zeros(n, bool), np.zeros(n, bool)
    seen_high: list[float] = []
    seen_low: list[float] = []
    for t in range(n):
        if t in known_high:
            seen_high.append(known_high[t])
        if t in known_low:
            seen_low.append(known_low[t])
        if len(seen_high) >= 2 and len(seen_low) >= 2:
            up[t] = seen_high[-1] > seen_high[-2] and seen_low[-1] > seen_low[-2]
            down[t] = seen_high[-1] < seen_high[-2] and seen_low[-1] < seen_low[-2]
    return up, down


def _trend_on_m15(h1: pd.DataFrame, m15: pd.DataFrame, p: dict) -> tuple[np.ndarray, np.ndarray]:
    up, down = swing_trend(h1, p["h1_swing_window"])
    hours, frames = p["timeframe_hours"], p["timeframes"]
    frame = h1[["time"]].assign(**{H1_UP: up, H1_DOWN: down})
    aligned = attach_closed_bars(m15, frame, hours[frames["signal"]], hours[frames["direction"]], [H1_UP, H1_DOWN])
    return (aligned[H1_UP] == True).to_numpy(), (aligned[H1_DOWN] == True).to_numpy()  # noqa: E712 (NaN を False 扱い)


def _in_session(m15: pd.DataFrame, p: dict) -> np.ndarray:
    hours, frames, session = p["timeframe_hours"], p["timeframes"], p["intraday"]
    close_minute = minutes_of_day(m15["time"] + pd.Timedelta(hours=hours[frames["signal"]]))
    return ((close_minute >= parse_hhmm(session["session_start_utc"])) & (close_minute <= parse_hhmm(session["last_entry_utc"]))).to_numpy()


def generate_swing_break_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict, diag: dict | None = None) -> pd.DataFrame:
    p = params
    n = len(m15)
    close = m15["close"].to_numpy()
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
    stats = {"breaks": 0, "blocked_by_session_or_trend": 0, "no_stop_point": 0, "stop_out_of_range": 0, "accepted": 0}

    cur_high = cur_low = None
    used: set[tuple[int, int]] = set()
    for t in range(1, n):
        if t in known_high:
            cur_high = known_high[t]
        if t in known_low:
            cur_low = known_low[t]
        if not np.isfinite(a[t]):
            continue
        for side, line, opposite in ((LONG, cur_high, cur_low), (SHORT, cur_low, cur_high)):
            if line is None or t - line[0] > p["level_max_age_bars"] or (side, line[0]) in used:
                continue
            level = line[1] + side * p["break_buffer_atr"] * a[t]
            if not ((close[t] > level and close[t - 1] <= level) if side == LONG else (close[t] < level and close[t - 1] >= level)):
                continue
            stats["breaks"] += 1
            if not (in_session[t] and (up[t] if side == LONG else down[t])):
                stats["blocked_by_session_or_trend"] += 1
                continue
            if opposite is None or (close[t] - opposite[1]) * side <= 0:
                stats["no_stop_point"] += 1
                continue
            stop = opposite[1] - side * p["sl_buffer_atr"] * a[t]
            dist = (close[t] - stop) * side
            if not (p["min_stop_atr"] * a[t] <= dist <= p["max_stop_atr"] * a[t]):
                stats["stop_out_of_range"] += 1
                continue
            used.add((side, line[0]))
            (enter_long if side == LONG else enter_short)[t] = True
            stop_distance[t], stop_price[t], tp[t] = dist, stop, p["rr"] * dist
            kind, name, wing = ("ขึ้น", "แนวต้าน swing high", "HH+HL") if side == LONG else ("ลง", "แนวรับ swing low", "LH+LL")
            reason[t] = (f"เบรก{name} {line[1]:.2f} (ปิด M15 {close[t]:.2f} เหนือ/ใต้เส้น + {p['break_buffer_atr']:g}×ATR), "
                         f"{f'เทรนด์ H1 {kind} ({wing})' if p.get('htf_trend', True) else 'ไม่กรองเทรนด์'} | SL {stop:.2f} (swing ฝั่งตรงข้าม), TP {p['rr']:g}R")
            stats["accepted"] += 1
    if diag is not None:
        diag.update(stats)
    zeros = np.zeros(n, bool)
    return pd.DataFrame({
        "time": m15["time"], "enter_long": enter_long, "enter_short": enter_short, "exit_long": zeros, "exit_short": zeros.copy(),
        "stop_distance": stop_distance, "entry_reason": reason, "take_profit_distance": tp, "stop_price": stop_price,
    })
