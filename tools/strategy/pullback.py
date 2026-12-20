"""H1 トレンド + M15 押し目の day trading 用シグナル生成（ema_pullback_* 共通）。
仕様は strategies/ema_pullback_stop/spec.md。entry_method だけが違う 3 つの strategy がこれを使う。
d1 引数 = H1（方向 TF）、h4 引数 = M15（シグナル TF）。"""
import numpy as np
import pandas as pd

from tools.analysis.indicators import atr, ema, pivots, rsi

from .base import ENTRY_LIMIT, ENTRY_MARKET, ENTRY_STOP
from .mtf import attach_closed_bars
from .session import minutes_of_day, parse_hhmm

WARMUP_MULTIPLE = 3  # ema_slow の何倍の本数を H1 の warm-up とみなすか
H1_UP, H1_DOWN = "h1_up", "h1_down"
LONG, SHORT = 1, -1
EMPTY_REASON = ""
RSI_CROSS, RSI_ABOVE = "cross", "above"


def _h1_regime(h1: pd.DataFrame, m15: pd.DataFrame, p: dict) -> tuple[np.ndarray, np.ndarray]:
    """確定済みの最新 H1 足の方向を M15 に付与する。EMA20/50 が絡んでいる間は両方 False（= 取引しない）。"""
    hours, frames = p["timeframe_hours"], p["timeframes"]
    close = h1["close"]
    fast, slow = ema(close, p["ema_fast_period"]), ema(close, p["ema_slow_period"])
    ready = np.arange(len(h1)) >= p["ema_slow_period"] * WARMUP_MULTIPLE
    slope_up = fast > fast.shift(p["slope_bars"])
    slope_down = fast < fast.shift(p["slope_bars"])
    frame = h1[["time"]].assign(
        **{
            H1_UP: ((close > slow) & (fast > slow) & slope_up).to_numpy() & ready,
            H1_DOWN: ((close < slow) & (fast < slow) & slope_down).to_numpy() & ready,
        }
    )
    aligned = attach_closed_bars(m15, frame, hours[frames["signal"]], hours[frames["direction"]], [H1_UP, H1_DOWN])
    return (aligned[H1_UP] == True).to_numpy(), (aligned[H1_DOWN] == True).to_numpy()  # noqa: E712 (NaN を False 扱い)


def _candle_masks(m15: pd.DataFrame, p: dict) -> dict[str, pd.Series]:
    o, h, l, c = (m15[k] for k in ("open", "high", "low", "close"))
    body, rng = (c - o).abs(), h - l
    lower_wick, upper_wick = np.minimum(o, c) - l, h - np.maximum(o, c)
    mult, share = p["pin_wick_body_multiple"], p["pin_wick_range_share"]
    return {
        "bull_engulf": (c.shift(1) < o.shift(1)) & (c > o) & (c >= o.shift(1)) & (o <= c.shift(1)),
        "bear_engulf": (c.shift(1) > o.shift(1)) & (c < o) & (c <= o.shift(1)) & (o >= c.shift(1)),
        "bull_pin": (lower_wick >= mult * body) & (lower_wick >= share * rng) & (rng > 0),
        "bear_pin": (upper_wick >= mult * body) & (upper_wick >= share * rng) & (rng > 0),
    }


def generate_pullback_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict, diag: dict | None = None) -> pd.DataFrame:
    """diag を渡すと、各フィルターで何件落ちたか（funnel）を書き込む。原因調査用で、シグナル自体は変えない。"""
    p = params
    n = len(m15)
    method = p["entry_method"]
    hours, frames = p["timeframe_hours"], p["timeframes"]

    reg_up, reg_down = _h1_regime(h1, m15, p)

    close, high, low = m15["close"], m15["high"], m15["low"]
    fast, slow = ema(close, p["ema_fast_period"]), ema(close, p["ema_slow_period"])
    a, r = atr(m15, p["atr_period"]), rsi(close, p["rsi_period"])
    candles = _candle_masks(m15, p)
    touch = p["touch_atr_multiple"] * a
    touched_buy = (low.rolling(p["touch_lookback_bars"]).min() <= np.maximum(fast, slow) + touch).to_numpy()
    touched_sell = (high.rolling(p["touch_lookback_bars"]).max() >= np.minimum(fast, slow) - touch).to_numpy()
    if p.get("rsi_mode", RSI_CROSS) == RSI_ABOVE:  # 緩い版: RSI が 50 の上/下にいるだけでよい
        rsi_up, rsi_down = (r > p["rsi_level"]).to_numpy(), (r < p["rsi_level"]).to_numpy()
    else:  # 厳しい版: 直前 bar から 50 をまたいだ瞬間だけ
        rsi_up = ((r.shift(1) <= p["rsi_level"]) & (r > p["rsi_level"])).to_numpy()
        rsi_down = ((r.shift(1) >= p["rsi_level"]) & (r < p["rsi_level"])).to_numpy()

    close_minute = minutes_of_day(m15["time"] + pd.Timedelta(hours=hours[frames["signal"]]))
    session = p["intraday"]
    in_session = ((close_minute >= parse_hhmm(session["session_start_utc"])) & (close_minute <= parse_hhmm(session["last_entry_utc"]))).to_numpy()

    buy_mask = reg_up & touched_buy & rsi_up & (candles["bull_engulf"] | candles["bull_pin"]).to_numpy() & in_session
    sell_mask = reg_down & touched_sell & rsi_down & (candles["bear_engulf"] | candles["bear_pin"]).to_numpy() & in_session

    window = p["pivot_window"]
    p_highs, p_lows = pivots(m15, window)
    hi_idx, hi_px = np.array([i for i, _ in p_highs]), np.array([x for _, x in p_highs])
    lo_idx, lo_px = np.array([i for i, _ in p_lows]), np.array([x for _, x in p_lows])
    # 利確までの余地を測る『重要な』高値・安値は、損切り用の小さい pivot より大きい窓で取る（小さい pivot だと毎回引っかかる）
    room_window = p["resistance_pivot_window"]
    r_highs, r_lows = pivots(m15, room_window)
    rh_idx, rh_px = np.array([i for i, _ in r_highs]), np.array([x for _, x in r_highs])
    rl_idx, rl_px = np.array([i for i, _ in r_lows]), np.array([x for _, x in r_lows])

    out = {
        "enter_long": np.zeros(n, bool), "enter_short": np.zeros(n, bool),
        "stop_distance": np.full(n, np.nan), "entry_price": np.full(n, np.nan),
        "stop_price": np.full(n, np.nan), "take_profit_distance": np.full(n, np.nan),
        "entry_reason": np.full(n, EMPTY_REASON, dtype=object),
    }
    o_, h_, l_, c_, a_, r_ = (m15["open"].to_numpy(), high.to_numpy(), low.to_numpy(), close.to_numpy(), a.to_numpy(), r.to_numpy())

    funnel = {"regime_and_touch_and_rsi_and_candle_in_session": int((buy_mask | sell_mask).sum()), "no_valid_swing": 0, "stop_on_wrong_side": 0, "no_room_for_target": 0}
    if diag is not None:
        gate = {
            "h1_regime": int((reg_up | reg_down).sum()), "touched_pullback": int(((reg_up & touched_buy) | (reg_down & touched_sell)).sum()),
            "rsi_cross": int(((reg_up & rsi_up) | (reg_down & rsi_down)).sum()),
            "candle": int(((reg_up & (candles["bull_engulf"] | candles["bull_pin"]).to_numpy()) | (reg_down & (candles["bear_engulf"] | candles["bear_pin"]).to_numpy())).sum()),
            "in_session": int(in_session.sum()),
        }
        diag.update(gate)

    for i in np.flatnonzero(buy_mask | sell_mask):
        side = LONG if buy_mask[i] else SHORT
        swing_idx, swing_px = (lo_idx, lo_px) if side == LONG else (hi_idx, hi_px)
        k = np.searchsorted(swing_idx, i - window, side="right") - 1  # 後ろに window 本そろって確定した pivot だけ
        if k < 0 or i - swing_idx[k] > p["swing_max_age_bars"] or not np.isfinite(a_[i]):
            funnel["no_valid_swing"] += 1
            continue
        stop_price = swing_px[k] - side * p["sl_buffer_atr"] * a_[i]

        if method == ENTRY_STOP:
            level = h_[i] + p["entry_buffer_atr"] * a_[i] if side == LONG else l_[i] - p["entry_buffer_atr"] * a_[i]
        elif method == ENTRY_LIMIT:
            span = h_[i] - l_[i]
            level = h_[i] - p["limit_retrace"] * span if side == LONG else l_[i] + p["limit_retrace"] * span
        else:  # market: 次の始値で入る。リスク計算の基準は判断 bar の終値
            level = c_[i]
        planned = (level - stop_price) * side
        if planned <= 0:
            funnel["stop_on_wrong_side"] += 1
            continue

        # 2R 以上の余地がなければ見送る（反対側の直近 pivot まで）
        other_idx, other_px = (rh_idx, rh_px) if side == LONG else (rl_idx, rl_px)
        recent = (other_idx <= i - room_window) & (other_idx >= i - p["resistance_lookback_bars"])
        ahead = other_px[recent][(other_px[recent] - level) * side > 0]
        if p.get("require_room", True) and len(ahead) and (np.min(np.abs(ahead - level))) < p["min_rr"] * planned:
            funnel["no_room_for_target"] += 1
            continue

        pattern = ("Bullish Engulfing" if candles["bull_engulf"].iloc[i] else "Pin Bar") if side == LONG else (
            "Bearish Engulfing" if candles["bear_engulf"].iloc[i] else "Pin Bar"
        )
        out["enter_long" if side == LONG else "enter_short"][i] = True
        out["stop_distance"][i] = planned
        out["stop_price"][i] = stop_price
        out["take_profit_distance"][i] = p["min_rr"] * planned
        out["entry_price"][i] = np.nan if method == ENTRY_MARKET else level
        direction = "ขาขึ้น" if side == LONG else "ขาลง"
        out["entry_reason"][i] = (
            f"H1 {direction} (EMA{p['ema_fast_period']}/{p['ema_slow_period']}), M15 ย่อแตะ EMA แล้วเกิด {pattern} + RSI {'ข้าม' if p.get('rsi_mode', RSI_CROSS) == RSI_CROSS else ('เหนือ' if side == LONG else 'ต่ำกว่า')} {p['rsi_level']:g} ({r_[i]:.0f}) "
            f"| เข้าแบบ {method} ที่ {level:.2f}, SL {stop_price:.2f} (ห่าง {planned:.2f}), TP {p['min_rr']:g}R"
        )

    if diag is not None:
        funnel["accepted"] = int(out["enter_long"].sum() + out["enter_short"].sum())
        diag.update(funnel)
    expiry = 1 if method == ENTRY_MARKET else p["entry_expiry_bars"]
    return pd.DataFrame(
        {
            "time": m15["time"],
            "enter_long": out["enter_long"], "enter_short": out["enter_short"],
            "exit_long": np.zeros(n, bool), "exit_short": np.zeros(n, bool),
            "stop_distance": out["stop_distance"], "entry_reason": out["entry_reason"],
            "entry_type": np.full(n, method, dtype=object), "entry_price": out["entry_price"],
            "entry_expiry_bars": np.full(n, expiry, dtype=float),
            "take_profit_distance": out["take_profit_distance"], "stop_price": out["stop_price"],
        }
    )
