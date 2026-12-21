"""M5 スキャルプ戦略 3 本のシグナル生成（m5_stretch_revert / m5_squeeze_burst / m5_sweep_reversal）。
仕様は strategies/<name>/spec.md。入力は確定済み M5 bar のみ（引数名 h4 = シグナル TF）。
すべて因果的: 行 t は bar t の終値までの情報だけを使う。時刻はすべて UTC。
ポジションを持っているかは strategy には分からないので、重複エントリーは engine が無視し、
cooldown は『直前のシグナルからの本数』で数える。"""
import numpy as np
import pandas as pd

from .session import minutes_of_day, parse_hhmm

LONG, SHORT = 1, -1
MINUTES_PER_HOUR = 60
EMPTY_REASON = ""
ASIAN_START_MIN, ASIAN_END_MIN = 0, 7 * MINUTES_PER_HOUR
MIN_ASIAN_COVERAGE = 0.8


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, period: int) -> pd.Series:
    """単純平均の ATR。period 本そろうまで NaN（warm-up 中は取引しない）。"""
    return true_range(df).rolling(period, min_periods=period).mean()


def rsi(close: pd.Series, period: int) -> pd.Series:
    """Wilder RSI（ewm は過去方向のみ）。period 本そろうまで NaN。"""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(loss != 0, 100.0).where(gain.notna() & loss.notna())


def session_vwap(df: pd.DataFrame, start_minute: int) -> pd.Series:
    """UTC 日ごとに start_minute から累積する VWAP（重みは tick_volume、なければ 1）。start 前は NaN。"""
    minute = minutes_of_day(df["time"])
    typical = (df["high"] + df["low"] + df["close"]) / 3
    weight = df["tick_volume"].astype(float) if "tick_volume" in df.columns else pd.Series(1.0, index=df.index)
    weight = weight.where(weight > 0, 1.0)
    active = minute >= start_minute
    day = df["time"].dt.date
    pv = (typical * weight).where(active, 0.0).groupby(day).cumsum()
    w = weight.where(active, 0.0).groupby(day).cumsum()
    return (pv / w).where(active & (w > 0))


def _bar_minutes(p: dict) -> int:
    return int(round(p["timeframe_hours"][p["timeframes"]["signal"]] * MINUTES_PER_HOUR))


def _entry_window(df: pd.DataFrame, p: dict, bar_minutes: int) -> np.ndarray:
    """bar の終値がエントリー可能時刻（entry_start_utc 〜 last_entry_utc）に入っているか。"""
    close_minute = minutes_of_day(df["time"] + pd.Timedelta(minutes=bar_minutes))
    return ((close_minute >= parse_hhmm(p["entry_start_utc"])) & (close_minute <= parse_hhmm(p["intraday"]["last_entry_utc"]))).to_numpy()


def _empty(df: pd.DataFrame) -> dict:
    n = len(df)
    return {
        "enter_long": np.zeros(n, bool), "enter_short": np.zeros(n, bool),
        "stop_distance": np.full(n, np.nan), "stop_price": np.full(n, np.nan),
        "tp": np.full(n, np.nan), "hold": np.full(n, np.nan), "reasons": np.full(n, EMPTY_REASON, dtype=object),
    }


def _frame(df: pd.DataFrame, o: dict) -> pd.DataFrame:
    n = len(df)
    return pd.DataFrame({
        "time": df["time"], "enter_long": o["enter_long"], "enter_short": o["enter_short"],
        "exit_long": np.zeros(n, bool), "exit_short": np.zeros(n, bool),
        "stop_distance": o["stop_distance"], "entry_reason": o["reasons"],
        "entry_type": np.full(n, "market", dtype=object), "entry_price": np.full(n, np.nan),
        "entry_expiry_bars": np.ones(n), "take_profit_distance": o["tp"], "stop_price": o["stop_price"],
        "max_hold_bars": o["hold"],
    })


def _record(o: dict, i: int, side: int, stop_dist: float, stop_price: float, tp: float, hold: float, reason: str) -> None:
    (o["enter_long"] if side == LONG else o["enter_short"])[i] = True
    o["stop_distance"][i], o["stop_price"][i], o["tp"][i], o["hold"][i], o["reasons"][i] = stop_dist, stop_price, tp, hold, reason


def generate_stretch_revert(m15: pd.DataFrame, m5: pd.DataFrame, params: dict) -> pd.DataFrame:
    p = params
    bar_minutes = _bar_minutes(p)
    n = len(m5)
    o = _empty(m5)
    close, open_ = m5["close"].to_numpy(float), m5["open"].to_numpy(float)
    a = atr(m5, p["atr_period"]).to_numpy(float)
    r = rsi(m5["close"], p["rsi_period"]).to_numpy(float)
    vwap = session_vwap(m5, parse_hhmm(p["intraday"]["session_start_utc"])).to_numpy(float)
    window = _entry_window(m5, p, bar_minutes)
    ready = np.isfinite(a) & np.isfinite(r) & np.isfinite(vwap) & (a > 0)

    last_signal = -10**9
    for i in np.flatnonzero(window & ready):
        if i - last_signal <= p["cooldown_bars"]:
            continue
        stretch = (close[i] - vwap[i]) / a[i]
        if stretch <= -p["stretch_atr"] and r[i] <= p["rsi_low"] and close[i] > open_[i]:
            side = LONG
        elif stretch >= p["stretch_atr"] and r[i] >= p["rsi_high"] and close[i] < open_[i]:
            side = SHORT
        else:
            continue
        stop = p["stop_atr"] * a[i]
        reward = (vwap[i] - close[i]) * side
        if reward < p["min_rr"] * stop:
            continue
        tp = min(reward, p["max_rr"] * stop)
        word = "ต่ำกว่า" if side == LONG else "สูงกว่า"
        _record(
            o, i, side, stop, np.nan, tp, p["max_hold_bars"],
            f"Stretch-revert: M5 ปิด {close[i]:.2f} {word} VWAP {vwap[i]:.2f} อยู่ {abs(stretch):.1f}xATR, RSI({p['rsi_period']}) {r[i]:.0f}, "
            f"แท่งกลับทิศ | SL {p['stop_atr']:g}xATR ({stop:.2f}), TP {tp:.2f} ({tp / stop:.1f}R), ปิดไม่เกิน {p['max_hold_bars']} แท่ง",
        )
        last_signal = i
    return _frame(m5, o)


def generate_squeeze_burst(m15: pd.DataFrame, m5: pd.DataFrame, params: dict) -> pd.DataFrame:
    p = params
    bar_minutes = _bar_minutes(p)
    n = len(m5)
    o = _empty(m5)
    high, low, close, open_ = (m5[c].to_numpy(float) for c in ("high", "low", "close", "open"))
    baseline = atr(m5, p["atr_period"]).shift(1).to_numpy(float)  # バースト bar 自身を含めない基準
    tr = true_range(m5)
    quiet = tr.shift(1).rolling(p["squeeze_bars"], min_periods=p["squeeze_bars"]).mean().to_numpy(float)
    prior_high = m5["high"].shift(1).rolling(p["squeeze_bars"], min_periods=p["squeeze_bars"]).max().to_numpy(float)
    prior_low = m5["low"].shift(1).rolling(p["squeeze_bars"], min_periods=p["squeeze_bars"]).min().to_numpy(float)
    window = _entry_window(m5, p, bar_minutes)
    ready = np.isfinite(baseline) & np.isfinite(quiet) & np.isfinite(prior_high) & (baseline > 0)
    funnel = {"squeezed": 0, "burst": 0, "accepted": 0}

    last_signal = -10**9
    for i in np.flatnonzero(window & ready):
        if i - last_signal <= p["cooldown_bars"]:
            continue
        if quiet[i] > p["squeeze_atr"] * baseline[i]:
            continue
        funnel["squeezed"] += 1
        span = high[i] - low[i]
        body = abs(close[i] - open_[i])
        if span <= 0 or body < p["burst_body_atr"] * baseline[i]:
            continue
        if close[i] > open_[i] and (close[i] - low[i]) / span >= p["close_extreme"] and close[i] > prior_high[i]:
            side = LONG
        elif close[i] < open_[i] and (high[i] - close[i]) / span >= p["close_extreme"] and close[i] < prior_low[i]:
            side = SHORT
        else:
            continue
        funnel["burst"] += 1
        stop_price = low[i] - p["stop_buffer_atr"] * baseline[i] if side == LONG else high[i] + p["stop_buffer_atr"] * baseline[i]
        stop = (close[i] - stop_price) * side
        if stop <= 0 or stop > p["max_stop_atr"] * baseline[i]:
            continue
        funnel["accepted"] += 1
        word = "เหนือ" if side == LONG else "ต่ำกว่า"
        _record(
            o, i, side, stop, stop_price, p["rr"] * stop, p["max_hold_bars"],
            f"Squeeze-burst: ช่วงเงียบ {p['squeeze_bars']} แท่ง (TR {quiet[i]:.2f} <= {p['squeeze_atr']:g}xATR48 {baseline[i]:.2f}), "
            f"แท่งเนื้อ {body:.2f} ({body / baseline[i]:.1f}xATR) ปิด {close[i]:.2f} {word}กรอบเงียบ | SL {stop_price:.2f}, TP {p['rr']:g}R, ปิดไม่เกิน {p['max_hold_bars']} แท่ง",
        )
        last_signal = i
    out = _frame(m5, o)
    out.attrs["funnel"] = funnel
    return out


def generate_sweep_reversal(m15: pd.DataFrame, m5: pd.DataFrame, params: dict) -> pd.DataFrame:
    p = params
    bar_minutes = _bar_minutes(p)
    o = _empty(m5)
    high, low, close = (m5[c].to_numpy(float) for c in ("high", "low", "close"))
    a = atr(m5, p["atr_period"]).to_numpy(float)
    minute = minutes_of_day(m5["time"]).to_numpy()
    days = m5["time"].dt.date.to_numpy()
    expected_asian = (ASIAN_END_MIN - ASIAN_START_MIN) // bar_minutes
    window_start, window_end = parse_hhmm(p["sweep_start_utc"]), parse_hhmm(p["sweep_end_utc"])
    funnel = {"days": 0, "asian_ok": 0, "range_ok": 0, "swept": 0, "accepted": 0}

    boundaries = np.flatnonzero(np.r_[True, days[1:] != days[:-1], True])
    for lo_i, hi_i in zip(boundaries[:-1], boundaries[1:]):
        funnel["days"] += 1
        idx = np.arange(lo_i, hi_i)
        asian = idx[(minute[idx] >= ASIAN_START_MIN) & (minute[idx] < ASIAN_END_MIN)]
        if len(asian) < MIN_ASIAN_COVERAGE * expected_asian:
            continue
        # 07:00 の時点でアジア時間が終わっていること（途中で切られたデータでは判断しない）
        if not (minute[idx] >= ASIAN_END_MIN).any():
            continue
        funnel["asian_ok"] += 1
        a_ref = a[asian[-1]]
        a_hi, a_lo = high[asian].max(), low[asian].min()
        if not np.isfinite(a_ref) or a_ref <= 0 or (a_hi - a_lo) < p["min_range_atr"] * a_ref:
            continue
        funnel["range_ok"] += 1

        up_start = down_start = None  # スイープ開始 bar とその極値
        up_extreme = down_extreme = np.nan
        up_dead = down_dead = False
        for i in idx[(minute[idx] >= window_start) & (minute[idx] < window_end)]:
            if not up_dead and up_start is None and high[i] > a_hi + p["sweep_min_atr"] * a_ref:
                up_start, up_extreme = i, high[i]
                funnel["swept"] += 1
            elif up_start is not None:
                up_extreme = max(up_extreme, high[i])
            if not down_dead and down_start is None and low[i] < a_lo - p["sweep_min_atr"] * a_ref:
                down_start, down_extreme = i, low[i]
                funnel["swept"] += 1
            elif down_start is not None:
                down_extreme = min(down_extreme, low[i])

            side = 0
            if up_start is not None and i - up_start >= p["reclaim_bars"]:
                up_start, up_dead = None, True  # 時間切れ（その日は再スイープを見ない）
            if down_start is not None and i - down_start >= p["reclaim_bars"]:
                down_start, down_dead = None, True
            if up_start is not None and close[i] < a_hi:
                side, extreme, edge = SHORT, up_extreme, a_hi
            elif down_start is not None and close[i] > a_lo:
                side, extreme, edge = LONG, down_extreme, a_lo
            if not side:
                continue
            stop_price = extreme + p["stop_buffer_atr"] * a_ref if side == SHORT else extreme - p["stop_buffer_atr"] * a_ref
            stop = (stop_price - close[i]) if side == SHORT else (close[i] - stop_price)
            far_side = (close[i] - a_lo) if side == SHORT else (a_hi - close[i])  # 反対側までの距離
            tp = min(p["rr"] * stop, far_side)
            if stop <= 0 or stop > p["max_stop_atr"] * a_ref or tp <= 0:
                break  # その日の最初のシグナルが使えなければ見送り（2 本目は探さない）
            funnel["accepted"] += 1
            word = "สูงกว่า" if side == SHORT else "ต่ำกว่า"
            _record(
                o, i, side, stop, stop_price, tp, p["max_hold_bars"],
                f"Sweep-reversal: ราคากวาด{'high' if side == SHORT else 'low'}เอเชีย {edge:.2f} ไป {extreme:.2f} ({word}กรอบ) "
                f"แล้ว M5 ปิดกลับในกรอบที่ {close[i]:.2f} | SL {stop_price:.2f}, TP {tp:.2f} ({tp / stop:.1f}R), ปิดไม่เกิน {p['max_hold_bars']} แท่ง",
            )
            break  # 1 日 1 トレード
    out = _frame(m5, o)
    out.attrs["funnel"] = funnel
    return out
