"""structure_break: M15 のスイング構造（HH+HL / LH+LL）が終値で崩れたら、その方向へ成行で入り 1:1 または次のスイング水準で利確する。
仕様は strategies/structure_break/spec.md。確定済みの bar だけを使う。"""
from bisect import bisect_left

import numpy as np
import pandas as pd

from tools.analysis.indicators import atr, pivots

from .session import minutes_of_day, parse_hhmm
from .smc import EMPTY_REASON, LONG, SHORT


def find_breaks(close: np.ndarray, highs: list, lows: list, window: int) -> list[tuple[int, int]]:
    """(bar, 方向) を返す。押し安値が確定した時点で HH+HL なら、その安値を「最後の支持線」として監視し、最初の終値割れで売り（逆も同じ）。
    smc.find_choch_events と違い、支持線からの弱い反発（切り下がった高値）が確定しても監視を続ける。"""
    events = []
    for side, levels, others in ((SHORT, lows, highs), (LONG, highs, lows)):
        known = {idx + window: k for k, (idx, _) in enumerate(levels)}
        other_idx = [i for i, _ in others]
        armed = None
        for t in range(len(close)):
            k = known.get(t)
            if k is not None:
                idx, level = levels[k]
                j = bisect_left(other_idx, idx)
                before = [px for _, px in others[max(0, j - 2):j]] if k else []
                trend = len(before) == 2 and (before[1] - before[0]) * side < 0 and (level - levels[k - 1][1]) * side < 0
                armed = level if trend else None
            if armed is not None and (close[t] - armed) * side > 0:
                events.append((t, side))
                armed = None
    return sorted(events)


def chart_target(entry: float, side: int, risk: float, t: int, atr_t: float, levels: list, p: dict) -> float | None:
    """進行方向にある最も近いスイング水準（min_rr × risk 以上離れたもの）の手前までの距離。levels は (bar, 価格) で、確定済みのものだけ使う。"""
    first, last = t - p["target_lookback_bars"], t - p["target_swing_window"]
    distances = [(px - entry) * side - p["target_buffer_atr"] * atr_t for i, px in levels if first <= i <= last]
    ahead = [d for d in distances if d >= p["min_rr"] * risk]
    return min(ahead) if ahead else None


def generate_structure_break_signals(m15: pd.DataFrame, params: dict) -> pd.DataFrame:
    p, n = params, len(m15)
    high, low, close = (m15[c].to_numpy(float) for c in ("high", "low", "close"))
    a = atr(m15, p["atr_period"]).to_numpy()
    session = p["intraday"]
    minute = minutes_of_day(m15["time"] + pd.Timedelta(hours=p["timeframe_hours"][p["timeframes"]["signal"]])).to_numpy()
    in_session = (minute >= parse_hhmm(session["session_start_utc"])) & (minute <= parse_hhmm(session["last_entry_utc"]))

    use_chart = p.get("chart_target", False)
    level_highs, level_lows = pivots(m15, p["target_swing_window"]) if use_chart else ([], [])
    enter_long, enter_short = np.zeros(n, bool), np.zeros(n, bool)
    stop_distance, stop_price, tp = (np.full(n, np.nan) for _ in range(3))
    reason = np.full(n, EMPTY_REASON, dtype=object)
    for t, side in find_breaks(close, *pivots(m15, p["swing_window"]), p["swing_window"]):
        if not in_session[t] or not np.isfinite(a[t]):
            continue
        wick = min(low[t - 1], low[t]) if side == LONG else max(high[t - 1], high[t])
        stop = wick - side * p["sl_buffer_atr"] * a[t]
        risk = (close[t] - stop) * side
        if risk <= 0:
            continue
        target_note = f"TP {p.get('rr', 0):g}R"
        if use_chart:
            first = t - p["target_lookback_bars"]
            levels = level_highs if side == LONG else level_lows
            levels = levels[bisect_left(levels, (first,)):bisect_left(levels, (t + 1,))]
            distance = chart_target(close[t], side, risk, t, a[t], levels, p)
            target_note = "ไม่ตั้ง TP (ไม่มีแนวข้างหน้า)"
            if distance is not None and p.get("only_open_space", False):
                continue
            if distance is not None:
                tp[t] = distance
                target_note = f"TP {close[t] + side * distance:.2f} ก่อนถึงแนวบนกราฟ ({distance / risk:.1f}R)"
        (enter_long if side == LONG else enter_short)[t] = True
        stop_distance[t], stop_price[t] = risk, stop
        if not use_chart:
            tp[t] = p["rr"] * risk
        old, level = ("ลง", "แนวต้าน") if side == LONG else ("ขึ้น", "แนวรับ")
        reason[t] = (f"โครงสร้างขา{old}แตก: M15 ปิด {close[t]:.2f} ทะลุ{level}ล่าสุด เข้า{'ซื้อ' if side == LONG else 'ขาย'} | "
                     f"SL {stop:.2f} (ปลายไส้), {target_note}")
    zeros = np.zeros(n, bool)
    return pd.DataFrame({
        "time": m15["time"], "enter_long": enter_long, "enter_short": enter_short, "exit_long": zeros, "exit_short": zeros.copy(),
        "stop_distance": stop_distance, "entry_reason": reason, "take_profit_distance": tp, "stop_price": stop_price,
    })
