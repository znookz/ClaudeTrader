"""未来参照の検査。backtester は strategy を実行する前に必ずこれを通す。"""
from typing import Callable

import pandas as pd

from .base import SIGNAL_COLUMNS

DEFAULT_CUT_FRACTIONS = (0.5, 0.7, 0.9)


def check_no_lookahead(
    generate_signals: Callable,
    d1: pd.DataFrame,
    h4: pd.DataFrame,
    params: dict,
    d1_hours: float,
    h4_hours: float,
    cut_fractions: tuple[float, ...] = DEFAULT_CUT_FRACTIONS,
) -> list[str]:
    """データを途中で切って再計算しても、それ以前の signal が変わらないことを確認する。
    切った時点で確定している D1 bar だけを渡す（実運用と同じ状況）。"""
    full = generate_signals(d1, h4, params)
    problems = []
    for fraction in cut_fractions:
        k = int(len(h4) * fraction)
        h4_cut = h4.iloc[:k].reset_index(drop=True)
        decision_time = h4_cut["time"].iloc[-1] + pd.Timedelta(hours=h4_hours)
        d1_cut = d1[d1["time"] + pd.Timedelta(hours=d1_hours) <= decision_time].reset_index(drop=True)

        part = generate_signals(d1_cut, h4_cut, params)
        # 必須列だけでなく、任意列（entry_price / stop_price など）の未来参照も検査する
        columns = list(dict.fromkeys(SIGNAL_COLUMNS + list(full.columns)))
        expected = full.iloc[:k].reset_index(drop=True)[columns]
        if not part[columns].reset_index(drop=True).equals(expected):
            problems.append(f"データを {fraction:.0%} で切ると過去の signal が変わる（未来参照の疑い）")
    return problems
