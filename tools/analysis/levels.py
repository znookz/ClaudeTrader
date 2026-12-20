import math

import pandas as pd

from .indicators import pivots

KIND_PIVOT = "pivot_cluster"
KIND_PREV_DAY = "prev_day"
KIND_PREV_WEEK = "prev_week"
KIND_ROUND = "round_number"


def cluster_prices(prices: list[float], tolerance: float) -> list[dict]:
    """昇順に並べ、グループ先頭から tolerance 以内の価格を 1 つの水準にまとめる。touches = まとめた本数。"""
    out, group = [], []
    for p in sorted(prices):
        if group and p - group[0] > tolerance:
            out.append({"price": sum(group) / len(group), "touches": len(group)})
            group = []
        group.append(p)
    if group:
        out.append({"price": sum(group) / len(group), "touches": len(group)})
    return out


def pivot_prices(df: pd.DataFrame, lookback_bars: int, window: int) -> list[float]:
    recent = df.tail(lookback_bars).reset_index(drop=True)
    highs, lows = pivots(recent, window)
    return [p for _, p in highs] + [p for _, p in lows]


def previous_day_week(d1: pd.DataFrame) -> list[dict]:
    """直近の確定日足 = 前日。最終 bar の ISO 週の 1 つ前の週 = 前週。"""
    last = d1.iloc[-1]
    items = [
        {"price": float(last["high"]), "kind": KIND_PREV_DAY, "touches": 1, "label": "prev_day_high"},
        {"price": float(last["low"]), "kind": KIND_PREV_DAY, "touches": 1, "label": "prev_day_low"},
    ]
    iso = d1["time"].dt.isocalendar()
    week_key = iso["year"].astype(int) * 100 + iso["week"].astype(int)
    earlier = sorted(set(week_key[week_key < week_key.iloc[-1]]))
    if earlier:
        week = d1[week_key == earlier[-1]]
        items += [
            {"price": float(week["high"].max()), "kind": KIND_PREV_WEEK, "touches": 1, "label": "prev_week_high"},
            {"price": float(week["low"].min()), "kind": KIND_PREV_WEEK, "touches": 1, "label": "prev_week_low"},
        ]
    return items


def round_numbers(price: float, step: float) -> list[dict]:
    below = math.floor(price / step) * step
    above = below + step
    return [
        {"price": round(p, 10), "kind": KIND_ROUND, "touches": 1, "label": "round_number"}
        for p in (below, above)
    ]


def build_levels(
    d1: pd.DataFrame,
    h4: pd.DataFrame,
    price: float,
    atr_direction: float,
    lcfg: dict,
    round_step: float,
) -> dict:
    """現在価格の下を support、上を resistance として近い順に返す。"""
    prices = pivot_prices(d1, lcfg["lookback_bars_direction"], lcfg["pivot_window"])
    prices += pivot_prices(h4, lcfg["lookback_bars_signal"], lcfg["pivot_window"])
    clusters = [
        {**c, "kind": KIND_PIVOT, "label": "pivot"}
        for c in cluster_prices(prices, lcfg["cluster_atr_multiple"] * atr_direction)
    ]
    everything = clusters + previous_day_week(d1) + round_numbers(price, round_step)

    limit = lcfg["max_levels_per_side"]
    support = sorted((l for l in everything if l["price"] < price), key=lambda l: price - l["price"])[:limit]
    resistance = sorted((l for l in everything if l["price"] >= price), key=lambda l: l["price"] - price)[:limit]
    return {"support": support, "resistance": resistance}
