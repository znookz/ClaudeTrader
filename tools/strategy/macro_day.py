"""macro_day: 公表済みの FRED 系列から macro score を作り、1 日 1 回その方向に成行で入る。仕様は strategies/macro_day/spec.md。
d1 引数 = H1（ATR 用）、h4 引数 = M15。観測日ではなく「使ってよい日」で系列を切る（公表ラグによる未来参照を防ぐ）。"""
from bisect import bisect_right

import numpy as np
import pandas as pd

from tools.analysis.indicators import atr
from tools.news.config import load_events_config
from tools.news.macro import aggregate, score_series

from .mtf import attach_closed_bars
from .session import minutes_of_day, parse_hhmm

ATR_COLUMN = "h1_atr"


def available_dates(dates: pd.Series, series_id: str, cfg: dict) -> pd.Series:
    """各観測値を使ってよい最初の日（00:00 UTC から）。週次公表の系列は観測週の月曜 + 固定日数。"""
    if series_id in cfg["weekly_series"]:
        week_start = dates - pd.to_timedelta(dates.dt.day_of_week, unit="D")
        return week_start + pd.Timedelta(days=cfg["weekly_days_after_week_start"])
    return dates + pd.offsets.BDay(cfg["lag_business_days"])


class MacroScorer:
    """ある日の 00:00 UTC 時点で公表済みの値だけから score を出す。"""

    def __init__(self, history: pd.DataFrame, params: dict, macro_cfg: dict):
        self.lookback, self.max_age = params["macro_lookback_days"], params["availability"]["max_age_days"]
        self.macro_cfg = {**macro_cfg, "bullish_above": params["score_threshold"], "bearish_below": -params["score_threshold"]}
        self.series = []
        for spec in macro_cfg["series"]:
            part = history[history["series"] == spec["id"]].sort_values("date")
            # 祝日などで順序が崩れないよう単調化する
            avail = available_dates(part["date"], spec["id"], params["availability"]).cummax()
            obs = list(zip(part["date"].dt.date, part["value"].astype(float)))
            self.series.append((spec, [d.date() for d in avail], obs))

    def score(self, day) -> dict | None:
        """系列が 1 つでも欠けるか古ければ None（取引しない）。"""
        components = []
        for spec, avail, obs in self.series:
            known = obs[: bisect_right(avail, day)]
            if not known or (day - known[-1][0]).days > self.max_age or (known[-1][0] - known[0][0]).days < self.lookback:
                return None
            components.append(score_series(known, spec, self.lookback))
        return aggregate(components, self.macro_cfg)


def generate_macro_day_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict, history: pd.DataFrame) -> pd.DataFrame:
    p, n = params, len(m15)
    hours, frames = p["timeframe_hours"], p["timeframes"]
    h1_atr = h1[["time"]].assign(**{ATR_COLUMN: atr(h1, p["atr_period"]).to_numpy()})
    a = attach_closed_bars(m15, h1_atr, hours[frames["signal"]], hours[frames["direction"]], [ATR_COLUMN])[ATR_COLUMN].to_numpy(float)
    close_time = m15["time"] + pd.Timedelta(hours=hours[frames["signal"]])
    at_entry = (minutes_of_day(close_time) == parse_hhmm(p["entry_time_utc"])).to_numpy()

    enter_long, enter_short = np.zeros(n, bool), np.zeros(n, bool)
    stop_distance = np.full(n, np.nan)
    reason = np.full(n, "", dtype=object)
    scorer = MacroScorer(history, p, load_events_config()["macro"])
    for t in np.flatnonzero(at_entry & np.isfinite(a) & (a > 0)):
        result = scorer.score(close_time.iloc[t].date())
        if result is None or result["macro_bias"] == "neutral":
            continue
        is_long = result["macro_bias"] == "bullish"
        (enter_long if is_long else enter_short)[t] = True
        stop_distance[t] = p["stop_atr_multiple"] * a[t]
        parts = ", ".join(f"{c['series']} {c['change']:+.2f}" for c in result["components"])
        reason[t] = (f"macro score {result['score']:+.2f} หนุนทอง{'ขึ้น' if is_long else 'ลง'} (เปลี่ยนใน {p['macro_lookback_days']} วัน: {parts}) | "
                     f"SL ห่าง {stop_distance[t]:.2f} ({p['stop_atr_multiple']:g}×ATR H1), ปิดสิ้นวัน")
    zeros = np.zeros(n, bool)
    return pd.DataFrame({
        "time": m15["time"], "enter_long": enter_long, "enter_short": enter_short, "exit_long": zeros, "exit_short": zeros.copy(),
        "stop_distance": stop_distance, "entry_reason": reason,
    })
