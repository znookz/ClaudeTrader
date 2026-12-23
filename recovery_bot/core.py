"""กติกาที่ใช้ร่วมกันระหว่าง backtest, dry-run และ demo (ไม่แตะ MT5)"""
import math

import numpy as np
import pandas as pd

LONG, SHORT = 1, -1
METHODS = ("none", "full", "split", "wider", "strict")
M15 = pd.Timedelta(minutes=15)


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _trend(bars: pd.DataFrame, rule: str, period: int) -> np.ndarray:
    """ทิศของ timeframe ใหญ่ ณ เวลาปิดของแต่ละแท่ง M15 ใช้เฉพาะแท่งใหญ่ที่ปิดแล้ว"""
    close = pd.Series(bars["close"].to_numpy(), index=pd.DatetimeIndex(bars["time"]))
    big = close.resample(rule).last().dropna()
    side = np.sign(big - big.ewm(span=period, adjust=False).mean())
    side.iloc[:period] = 0
    side.index = side.index + pd.Timedelta(rule)  # ใช้ได้หลังแท่งใหญ่ปิด
    return side.reindex(close.index + M15, method="ffill").fillna(0).to_numpy().astype(int)


def signals(bars: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """ต่อแท่ง M15 หนึ่งแท่ง: side (+1/-1/0), atr, h4 (ทิศ H4) จากข้อมูลถึงแท่งนั้นเท่านั้น"""
    h, l, c, o = (bars[k] for k in ("high", "low", "close", "open"))
    prev = c.shift(1).fillna(o)
    tr = pd.concat([h - l, (h - prev).abs(), (l - prev).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / rules["atr_period"], adjust=False).mean()
    ema = c.ewm(span=rules["ema_m15"], adjust=False).mean()
    h1 = _trend(bars, "1h", rules["ema_h1"])
    buy = (h1 == LONG) & (l <= ema) & (c > ema) & (c > o)
    sell = (h1 == SHORT) & (h >= ema) & (c < ema) & (c < o)
    side = np.where(buy, LONG, np.where(sell, SHORT, 0))
    return pd.DataFrame({"side": side, "atr": atr.to_numpy(), "h4": _trend(bars, "4h", rules["ema_h1"])},
                        index=bars.index)


def plan(rules: dict, method: str, deficit: float, atr: float, contract: float) -> tuple[float, float, float]:
    """(lot, ระยะ SL, ระยะ TP) ของไม้ถัดไป"""
    sl = rules["sl_atr"] * atr
    tp, lot = rules["rr"] * sl, rules["lot"]
    if deficit > 0 and method != "none":
        need = deficit + rules["daily_goal_usd"]
        if method in ("split", "strict"):
            need = deficit / rules["split_parts"] + rules["daily_goal_usd"]
        if method == "wider":
            tp = min(max(tp, need / (lot * contract)), rules["max_rr"] * sl)
        else:
            raw = need / (tp * contract)
            lot = min(max(lot, math.ceil(round(raw * 100, 6)) / 100), rules["max_lot"])
    return lot, sl, tp


def allowed(method: str, deficit: float, side: int, h4: int) -> bool:
    return not (method == "strict" and deficit > 0 and h4 != side)


def can_open(rules: dict, weekday: int, minute: int, spread: float, today_pnl: float, today_trades: int) -> bool:
    return (weekday < 5 and minutes(rules["session_start_utc"]) <= minute < minutes(rules["session_end_utc"])
            and spread <= rules["max_spread"] and today_pnl < rules["daily_goal_usd"]
            and today_trades < rules["max_trades_per_day"])


def next_deficit(deficit: float, pnl: float) -> float:
    return max(0.0, deficit - pnl)
