import numpy as np
import pandas as pd

from tools.analysis.indicators import atr
from tools.analysis.report import TREND_RANGE, trend_series
from tools.strategy.mtf import attach_closed_bars

REGIME_COLUMN = "d1_regime"
READY_COLUMN = "d1_ready"
EMPTY_STOP = float("nan")
EMPTY_REASON = ""


def generate_signals(d1: pd.DataFrame, h4: pd.DataFrame, params: dict) -> pd.DataFrame:
    """D1 がレンジの間だけ、H4 の Bollinger バンド外への行き過ぎを逆張りする。仕様は spec.md。"""
    hours, frames = params["timeframe_hours"], params["timeframes"]
    warmup = params["trend"]["ema_slow"] * 2

    # warm-up 中の D1 は trend_series が range 扱いにするので、取引可能かを別列で持つ
    d1_frame = d1[["time"]].assign(
        **{
            REGIME_COLUMN: trend_series(d1, params["trend"], warmup_bars=warmup),
            READY_COLUMN: np.arange(len(d1)) >= warmup,
        }
    )
    aligned = attach_closed_bars(
        h4, d1_frame, hours[frames["signal"]], hours[frames["direction"]], [REGIME_COLUMN, READY_COLUMN]
    )
    in_range = (aligned[READY_COLUMN] == True) & (aligned[REGIME_COLUMN] == TREND_RANGE)  # noqa: E712 (NaN を False 扱い)

    close, window = h4["close"], params["bb_window"]
    mean = close.rolling(window).mean()
    band = params["bb_std"] * close.rolling(window).std(ddof=0)
    upper, lower = mean + band, mean - band

    enter_long = ((close < lower) & in_range).astype(bool)
    enter_short = ((close > upper) & in_range).astype(bool)
    stop = params["stop_atr_multiple"] * atr(h4, params["atr_period"])

    reasons = pd.Series(EMPTY_REASON, index=h4.index, dtype=object)
    for i in h4.index[enter_long]:
        reasons[i] = (
            f"D1 ไม่มีเทรนด์ (range), H4 ปิด {close[i]:.2f} ต่ำกว่า Bollinger ล่าง {lower[i]:.2f} "
            f"(ค่าเฉลี่ย {window} แท่ง {mean[i]:.2f}) คาดว่าเด้งกลับหาค่าเฉลี่ย"
        )
    for i in h4.index[enter_short]:
        reasons[i] = (
            f"D1 ไม่มีเทรนด์ (range), H4 ปิด {close[i]:.2f} สูงกว่า Bollinger บน {upper[i]:.2f} "
            f"(ค่าเฉลี่ย {window} แท่ง {mean[i]:.2f}) คาดว่าย่อกลับหาค่าเฉลี่ย"
        )

    return pd.DataFrame(
        {
            "time": h4["time"],
            "enter_long": enter_long,
            "enter_short": enter_short,
            "exit_long": ((close >= mean) | ~in_range).astype(bool),
            "exit_short": ((close <= mean) | ~in_range).astype(bool),
            "stop_distance": stop.where(enter_long | enter_short, EMPTY_STOP),
            "entry_reason": reasons,
        }
    )
