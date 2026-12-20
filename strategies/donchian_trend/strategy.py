import pandas as pd

from tools.analysis.indicators import atr
from tools.analysis.report import TREND_DOWN, TREND_UP, trend_series
from tools.strategy.mtf import attach_closed_bars

TREND_COLUMN = "d1_trend"
EMPTY_STOP = float("nan")
EMPTY_REASON = ""


def generate_signals(d1: pd.DataFrame, h4: pd.DataFrame, params: dict) -> pd.DataFrame:
    """D1 のトレンド方向に、H4 の Donchian ブレイクアウトで入る。仕様は spec.md。"""
    hours, frames = params["timeframe_hours"], params["timeframes"]
    warmup = params["trend"]["ema_slow"] * 2

    d1_frame = d1[["time"]].assign(**{TREND_COLUMN: trend_series(d1, params["trend"], warmup_bars=warmup)})
    trend = attach_closed_bars(
        h4, d1_frame, hours[frames["signal"]], hours[frames["direction"]], [TREND_COLUMN]
    )[TREND_COLUMN]

    close = h4["close"]
    entry_n, exit_n = params["entry_window"], params["exit_window"]
    prior_high = h4["high"].rolling(entry_n).max().shift(1)
    prior_low = h4["low"].rolling(entry_n).min().shift(1)
    exit_low = h4["low"].rolling(exit_n).min().shift(1)
    exit_high = h4["high"].rolling(exit_n).max().shift(1)

    enter_long = ((close > prior_high) & (trend == TREND_UP)).astype(bool)
    enter_short = ((close < prior_low) & (trend == TREND_DOWN)).astype(bool)
    stop = params["stop_atr_multiple"] * atr(h4, params["atr_period"])

    reasons = pd.Series(EMPTY_REASON, index=h4.index, dtype=object)
    for i in h4.index[enter_long]:
        reasons[i] = f"D1 上昇トレンド、H4 終値 {close[i]:.2f} が直近{entry_n}本高値 {prior_high[i]:.2f} を上抜け"
    for i in h4.index[enter_short]:
        reasons[i] = f"D1 下降トレンド、H4 終値 {close[i]:.2f} が直近{entry_n}本安値 {prior_low[i]:.2f} を下抜け"

    return pd.DataFrame(
        {
            "time": h4["time"],
            "enter_long": enter_long,
            "enter_short": enter_short,
            "exit_long": ((close < exit_low) | (trend == TREND_DOWN)).astype(bool),
            "exit_short": ((close > exit_high) | (trend == TREND_UP)).astype(bool),
            "stop_distance": stop.where(enter_long | enter_short, EMPTY_STOP),
            "entry_reason": reasons,
        }
    )
