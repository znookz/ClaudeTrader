"""純 pandas のインジケーター。入力は time/open/high/low/close 列を持つ確定済み bar。
bar t の値は t 以前の bar だけで決まる（未来参照なし）。"""
import numpy as np
import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    parts = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    )
    return parts.max(axis=1)


def atr(df: pd.DataFrame, period: int) -> pd.Series:
    """Wilder 平滑化の ATR。"""
    return true_range(df).ewm(alpha=1 / period, adjust=False).mean()


def adx(df: pd.DataFrame, period: int) -> pd.Series:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)

    atr_ = atr(df, period).replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / period, adjust=False).mean()


def rsi(series: pd.Series, period: int) -> pd.Series:
    """Wilder の RSI（0〜100）。"""
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    return 100 - 100 / (1 + gain / loss)  # loss=0 かつ gain>0 は inf になり RSI=100、両方 0 は NaN


def pivots(df: pd.DataFrame, window: int) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """確定済み pivot high / low を (index, price) で返す。
    前後 window 本の中で唯一の最高値/最安値。後ろに window 本そろうまで確定しないので
    末尾 window 本は対象外（未来参照を避ける）。"""
    highs, lows = df["high"].to_numpy(), df["low"].to_numpy()
    pivot_highs, pivot_lows = [], []
    for i in range(window, len(df) - window):
        seg_h = highs[i - window : i + window + 1]
        if highs[i] == seg_h.max() and (seg_h == highs[i]).sum() == 1:
            pivot_highs.append((i, float(highs[i])))
        seg_l = lows[i - window : i + window + 1]
        if lows[i] == seg_l.min() and (seg_l == lows[i]).sum() == 1:
            pivot_lows.append((i, float(lows[i])))
    return pivot_highs, pivot_lows
