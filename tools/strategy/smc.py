"""Smart Money Concepts 風のシグナル（smc_choch_ob / smc_fvg）。仕様と定義は各 strategy の spec.md。
CHoCH・Order Block・FVG は裁量では定義が揺れるので、spec の数値定義に固定している。確定済みの bar だけを使う。
d1 引数 = H1（方向 / HTF バイアス）、h4 引数 = M15（シグナル）。"""
import numpy as np
import pandas as pd

from tools.analysis.indicators import atr, pivots, rsi

from .pullback import _h1_regime
from .session import minutes_of_day, parse_hhmm

LONG, SHORT = 1, -1
EMPTY_REASON = ""


def _gate(h1: pd.DataFrame, m15: pd.DataFrame, p: dict) -> tuple[np.ndarray, np.ndarray]:
    """(買いを出してよい bar, 売りを出してよい bar)。セッション内かつ（htf_bias なら）H1 の向きが一致。"""
    hours, frames = p["timeframe_hours"], p["timeframes"]
    close_minute = minutes_of_day(m15["time"] + pd.Timedelta(hours=hours[frames["signal"]]))
    session = p["intraday"]
    in_session = ((close_minute >= parse_hhmm(session["session_start_utc"])) & (close_minute <= parse_hhmm(session["last_entry_utc"]))).to_numpy()
    if not p.get("htf_bias", True):
        return in_session, in_session
    reg_up, reg_down = _h1_regime(h1, m15, p)
    return in_session & reg_up, in_session & reg_down


def find_choch_events(m15: pd.DataFrame, window: int) -> list[tuple[int, int, int]]:
    """CHoCH を (発生 bar, 方向, 起点スイングの bar 番号) で返す。スイングは window 本後に確定するまで使わない。"""
    close = m15["close"].to_numpy()
    p_highs, p_lows = pivots(m15, window)
    known_high = {idx + window: (idx, px) for idx, px in p_highs}
    known_low = {idx + window: (idx, px) for idx, px in p_lows}
    highs, lows = [], []
    fired_high, fired_low = set(), set()
    events = []
    for t in range(len(m15)):
        if t in known_high:
            highs.append(known_high[t])
        if t in known_low:
            lows.append(known_low[t])
        if len(highs) < 2 or len(lows) < 2:
            continue
        bearish = highs[-1][1] < highs[-2][1] and lows[-1][1] < lows[-2][1]
        bullish = highs[-1][1] > highs[-2][1] and lows[-1][1] > lows[-2][1]
        if bearish and close[t] > highs[-1][1] and highs[-1][0] not in fired_high:
            fired_high.add(highs[-1][0])
            events.append((t, LONG, lows[-1][0]))
        elif bullish and close[t] < lows[-1][1] and lows[-1][0] not in fired_low:
            fired_low.add(lows[-1][0])
            events.append((t, SHORT, highs[-1][0]))
    return events


def _frame(m15: pd.DataFrame, arrays: dict, expiry: int) -> pd.DataFrame:
    n = len(m15)
    return pd.DataFrame(
        {
            "time": m15["time"], "enter_long": arrays["enter_long"], "enter_short": arrays["enter_short"],
            "exit_long": np.zeros(n, bool), "exit_short": np.zeros(n, bool),
            "stop_distance": arrays["stop_distance"], "entry_reason": arrays["entry_reason"],
            "entry_type": np.full(n, "limit", dtype=object), "entry_price": arrays["entry_price"],
            "entry_expiry_bars": np.full(n, float(expiry)), "take_profit_distance": arrays["tp"], "stop_price": arrays["stop_price"],
        }
    )


def _empty(n: int) -> dict:
    return {
        "enter_long": np.zeros(n, bool), "enter_short": np.zeros(n, bool), "stop_distance": np.full(n, np.nan),
        "entry_price": np.full(n, np.nan), "stop_price": np.full(n, np.nan), "tp": np.full(n, np.nan),
        "entry_reason": np.full(n, EMPTY_REASON, dtype=object),
    }


def _set(out: dict, i: int, side: int, level: float, stop: float, p: dict, reason: str) -> None:
    planned = (level - stop) * side
    out["enter_long" if side == LONG else "enter_short"][i] = True
    out["stop_distance"][i], out["stop_price"][i], out["entry_price"][i] = planned, stop, level
    out["tp"][i] = p["rr"] * planned
    out["entry_reason"][i] = reason


def generate_choch_ob_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict, diag: dict | None = None) -> pd.DataFrame:
    p = params
    n = len(m15)
    open_, high, low, close = (m15[c].to_numpy() for c in ("open", "high", "low", "close"))
    a = atr(m15, p["atr_period"]).to_numpy()
    gate_long, gate_short = _gate(h1, m15, p)

    out = _empty(n)
    events = find_choch_events(m15, p["swing_window"])
    stats = {"choch_events": len(events), "blocked_by_session_or_bias": 0, "no_order_block": 0, "bad_geometry": 0, "accepted": 0}
    for t, side, origin in events:
        if not (gate_long[t] if side == LONG else gate_short[t]) or not np.isfinite(a[t]):
            stats["blocked_by_session_or_bias"] += 1
            continue
        # 起点スイングの bar 以前で、最後の逆色ローソク足 = Order Block
        lo_k = max(0, origin - p["ob_search_bars"] + 1)
        candidates = [k for k in range(origin, lo_k - 1, -1) if (close[k] < open_[k] if side == LONG else close[k] > open_[k])]
        if not candidates:
            stats["no_order_block"] += 1
            continue
        ob = candidates[0]
        zone_low, zone_high = low[ob], high[ob]
        span = zone_high - zone_low
        if side == LONG:
            level, stop = zone_high - p["entry_fraction"] * span, zone_low - p["sl_buffer_atr"] * a[t]
        else:
            level, stop = zone_low + p["entry_fraction"] * span, zone_high + p["sl_buffer_atr"] * a[t]
        if (level - stop) * side <= 0 or (side == LONG and level >= close[t]) or (side == SHORT and level <= close[t]):
            stats["bad_geometry"] += 1
            continue
        kind = "ขึ้น" if side == LONG else "ลง"
        _set(out, t, side, level, stop, p,
             f"SMC CHoCH {kind}: M15 ปิด {close[t]:.2f} ทะลุสวิงล่าสุด, OB โซน {zone_low:.2f}-{zone_high:.2f}, ตั้ง limit {level:.2f} "
             f"(ครึ่งโซน) | SL {stop:.2f}, TP {p['rr']:g}R | H1 bias ตรงทิศ")
        stats["accepted"] += 1
    if diag is not None:
        diag.update(stats)
    return _frame(m15, out, p["expiry_bars"])


def generate_fvg_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict, diag: dict | None = None) -> pd.DataFrame:
    p = params
    n = len(m15)
    open_, high, low, close = (m15[c].to_numpy() for c in ("open", "high", "low", "close"))
    a = atr(m15, p["atr_period"]).to_numpy()
    gate_long, gate_short = _gate(h1, m15, p)

    out = _empty(n)
    stats = {"gaps_found": 0, "blocked_by_session_or_bias": 0, "bad_geometry": 0, "accepted": 0}
    for i in range(2, n):
        if not np.isfinite(a[i - 1]):
            continue
        body = close[i - 1] - open_[i - 1]
        bull = low[i] > high[i - 2] and body >= p["impulse_body_atr"] * a[i - 1] and (low[i] - high[i - 2]) >= p["min_gap_atr"] * a[i - 1]
        bear = high[i] < low[i - 2] and -body >= p["impulse_body_atr"] * a[i - 1] and (low[i - 2] - high[i]) >= p["min_gap_atr"] * a[i - 1]
        if not (bull or bear):
            continue
        stats["gaps_found"] += 1
        side = LONG if bull else SHORT
        if not (gate_long[i] if side == LONG else gate_short[i]):
            stats["blocked_by_session_or_bias"] += 1
            continue
        if side == LONG:
            gap_low, gap_high = high[i - 2], low[i]
            level, stop = gap_high - p["entry_fraction"] * (gap_high - gap_low), low[i - 1] - p["sl_buffer_atr"] * a[i - 1]
        else:
            gap_low, gap_high = high[i], low[i - 2]
            level, stop = gap_low + p["entry_fraction"] * (gap_high - gap_low), high[i - 1] + p["sl_buffer_atr"] * a[i - 1]
        if (level - stop) * side <= 0:
            stats["bad_geometry"] += 1
            continue
        kind = "ขึ้น" if side == LONG else "ลง"
        _set(out, i, side, level, stop, p,
             f"SMC FVG {kind}: ช่องว่าง {gap_low:.2f}-{gap_high:.2f} (แท่ง impulse ตัวแท่ง {abs(body):.2f} ≥ {p['impulse_body_atr']:g}×ATR), "
             f"ตั้ง limit {level:.2f} (ครึ่งช่อง) | SL {stop:.2f}, TP {p['rr']:g}R | H1 bias ตรงทิศ")
        stats["accepted"] += 1
    if diag is not None:
        diag.update(stats)
    return _frame(m15, out, p["expiry_bars"])


def generate_signal_program(h1: pd.DataFrame, m15: pd.DataFrame, params: dict) -> pd.DataFrame:
    """smc_signal: CHoCH+OB または FVG の limit シグナルを、H1 トレンド（各 generator 内）と M15 RSI で絞って 1 本の frame にまとめる。
    同じ bar で両方が同方向なら CHoCH+OB を採用して理由に両方を書く。逆方向なら見送る。"""
    p = params
    a = generate_choch_ob_signals(h1, m15, p)
    b = generate_fvg_signals(h1, m15, p)
    r = rsi(m15["close"], p["rsi_period"]).to_numpy()
    with np.errstate(invalid="ignore"):
        ok_long, ok_short = r <= p["rsi_long_max"], r >= p["rsi_short_min"]
    a_long, a_short = a["enter_long"].to_numpy() & ok_long, a["enter_short"].to_numpy() & ok_short
    b_long, b_short = b["enter_long"].to_numpy() & ok_long, b["enter_short"].to_numpy() & ok_short
    conflict = (a_long | b_long) & (a_short | b_short)
    a_long, a_short, b_long, b_short = (x & ~conflict for x in (a_long, a_short, b_long, b_short))

    use_a = a_long | a_short
    use_b = (b_long | b_short) & ~use_a
    out = a.copy()
    cols = ["stop_distance", "entry_reason", "entry_price", "take_profit_distance", "stop_price"]
    for col in cols:
        out[col] = np.where(use_b, b[col].to_numpy(), a[col].to_numpy())
    out["enter_long"] = a_long | (b_long & ~use_a)
    out["enter_short"] = a_short | (b_short & ~use_a)
    entry = (out["enter_long"] | out["enter_short"]).to_numpy()
    both = (a_long & b_long) | (a_short & b_short)
    reasons = out["entry_reason"].to_numpy(object)
    for i in np.flatnonzero(entry):
        tag = "CHoCH+OB+FVG ตรงกัน" if both[i] else ("CHoCH+OB" if use_a[i] else "FVG")
        reasons[i] = f"[{tag}] {reasons[i]} | RSI(M15) {r[i]:.0f}"
    out["entry_reason"] = reasons
    # エントリーのない bar は、各 generator の既定（NaN / 空文字）に揃える
    for col in cols[2:] + ["stop_distance"]:
        out.loc[~entry, col] = np.nan
    out.loc[~entry, "entry_reason"] = EMPTY_REASON
    return out
