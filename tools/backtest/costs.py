from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta

import numpy as np
import pandas as pd

WEEKDAYS_WITH_ROLLOVER = range(0, 5)  # 月〜金（Python weekday）
DAYS_PER_WEEK = 7


@dataclass(frozen=True)
class Costs:
    point: float
    swap_long_points: float
    swap_short_points: float
    rollover3days: int  # MT5: 0=日曜 ... 6=土曜
    rollover_hour_utc: int
    slippage_spread_multiple: float
    stop_slippage_spread_multiple: float
    commission_points: float
    spread_multiplier: float = 1.0
    swap_multiplier: float = 1.0

    def stressed(self, factor: float) -> "Costs":
        """spread・slippage・swap・commission をまとめて factor 倍にする。"""
        return replace(
            self,
            slippage_spread_multiple=self.slippage_spread_multiple * factor,
            stop_slippage_spread_multiple=self.stop_slippage_spread_multiple * factor,
            commission_points=self.commission_points * factor,
            spread_multiplier=self.spread_multiplier * factor,
            swap_multiplier=self.swap_multiplier * factor,
        )


def build_costs(symbol: str, symbol_info: dict, bt_cfg: dict) -> Costs:
    """symbol_info.json と config から Costs を作る。swap が points 以外で手動指定もないなら失敗する。"""
    ccfg = bt_cfg["costs"]
    manual = ccfg.get("swap_manual", {}).get(symbol)
    if manual is not None:
        long_pts, short_pts = manual["long"], manual["short"]
        rollover3 = manual.get("rollover3days", symbol_info.get("swap_rollover3days", 3))
    elif symbol_info["swap_mode"] == 0:
        long_pts = short_pts = 0.0
        rollover3 = symbol_info.get("swap_rollover3days", 3)
    elif symbol_info["swap_mode"] == ccfg["swap_mode_points"]:
        long_pts, short_pts = symbol_info["swap_long"], symbol_info["swap_short"]
        rollover3 = symbol_info["swap_rollover3days"]
    else:
        raise NotImplementedError(
            f"{symbol}: swap_mode={symbol_info['swap_mode']} は未対応。"
            f"config/backtest.toml の [costs.swap_manual.{symbol}] に points/日で指定する"
        )
    return Costs(
        point=symbol_info["point"],
        swap_long_points=long_pts,
        swap_short_points=short_pts,
        rollover3days=rollover3,
        rollover_hour_utc=ccfg["rollover_hour_utc"],
        slippage_spread_multiple=ccfg["slippage_spread_multiple"],
        stop_slippage_spread_multiple=ccfg["stop_slippage_spread_multiple"],
        commission_points=ccfg["commission_points_round_turn"],
    )


def rollover_charges(entry: pd.Timestamp, exit_: pd.Timestamp, costs: Costs) -> int:
    """保有中に通過した rollover の回数。水曜など rollover3days の曜日は 3 回分。土日は rollover なし。"""
    count = 0
    day = entry.normalize()
    while day <= exit_:
        instant = day + timedelta(hours=costs.rollover_hour_utc)
        if entry < instant <= exit_ and instant.weekday() in WEEKDAYS_WITH_ROLLOVER:
            mt5_day = (instant.weekday() + 1) % DAYS_PER_WEEK
            count += 3 if mt5_day == costs.rollover3days else 1
        day += timedelta(days=1)
    return count
