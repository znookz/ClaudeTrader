"""news_drift: 高インパクト指標（CPI / NFP / FOMC）の発表後、最初の値動きの方向に成行で入り、一定本数で時間決済する。
仕様は strategies/news_drift/spec.md。使うのは発表の予定時刻と確定済みの bar だけ（指標の数値は使わない）。"""
import json

import numpy as np
import pandas as pd

from tools.analysis.indicators import atr
from tools.backtest.config import load_backtest_config
from tools.data.config import REPO_ROOT
from tools.news.config import load_events_config

from .mtf import attach_closed_bars
from .session import minutes_of_day, parse_hhmm

ATR_COLUMN = "h1_atr"


def load_release_schedule() -> list[tuple[pd.Timestamp, str]]:
    """blackout 対象（高インパクト）の (発表時刻, 名前)。カレンダーがなければ失敗する。"""
    path = REPO_ROOT / load_backtest_config()["run"]["events_file"]
    impacts = load_events_config()["calendar"]["blackout_impacts"]
    return [(pd.Timestamp(e["time_utc"]), e["name"]) for e in json.loads(path.read_text(encoding="utf-8")) if e["impact"] in impacts]


def generate_news_drift_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict, releases: list[tuple[pd.Timestamp, str]]) -> pd.DataFrame:
    p, n = params, len(m15)
    hours, frames, session = p["timeframe_hours"], p["timeframes"], p["intraday"]
    bar = pd.Timedelta(hours=hours[frames["signal"]])
    h1_atr = h1[["time"]].assign(**{ATR_COLUMN: atr(h1, p["atr_period"]).to_numpy()})
    a = attach_closed_bars(m15, h1_atr, hours[frames["signal"]], hours[frames["direction"]], [ATR_COLUMN])[ATR_COLUMN].to_numpy(float)
    close = m15["close"].to_numpy(float)
    close_time = m15["time"] + bar
    index_by_close = {t: i for i, t in enumerate(close_time)}
    close_minute = minutes_of_day(close_time).to_numpy()
    first, last = parse_hhmm(session["session_start_utc"]), parse_hhmm(session["last_entry_utc"])

    enter_long, enter_short = np.zeros(n, bool), np.zeros(n, bool)
    stop_distance, hold = np.full(n, np.nan), np.full(n, np.nan)
    reason = np.full(n, "", dtype=object)
    for released, name in releases:
        before = index_by_close.get(released)                       # 発表の瞬間に確定した bar（発表前の最後の価格）
        t = index_by_close.get(released + p["settle_bars"] * bar)
        if before is None or t is None or not (first <= close_minute[t] <= last) or not np.isfinite(a[t]) or a[t] <= 0:
            continue
        move = close[t] - close[before]
        if move == 0:
            continue
        (enter_long if move > 0 else enter_short)[t] = True
        stop_distance[t] = max(abs(move), p["stop_atr_multiple"] * a[t])
        hold[t] = p["hold_bars"]
        reason[t] = (f"ข่าว {name} {released:%H:%M} UTC: ราคา{'ขึ้น' if move > 0 else 'ลง'} {abs(move):.2f} หลังประกาศ {p['settle_bars'] * 15} นาที เข้าตามทิศ | "
                     f"SL ห่าง {stop_distance[t]:.2f}, ถือไม่เกิน {p['hold_bars'] * 15} นาที")
    zeros = np.zeros(n, bool)
    return pd.DataFrame({
        "time": m15["time"], "enter_long": enter_long, "enter_short": enter_short, "exit_long": zeros, "exit_short": zeros.copy(),
        "stop_distance": stop_distance, "entry_reason": reason, "max_hold_bars": hold,
    })
