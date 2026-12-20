"""保存済みデータから market view (trend / levels / volatility) を作る。
実行: python -m tools.analysis.report [SYMBOL ...]"""
import json
import sys

import numpy as np
import pandas as pd

from tools.data import store
from tools.data.config import data_dir, load_market_config
from tools.data.validate import validate_bars

from .config import load_analysis_config
from .indicators import adx, atr, ema
from .levels import build_levels

TREND_UP = "up"
TREND_DOWN = "down"
TREND_RANGE = "range"
ALIGNED = "aligned"
CONFLICT = "conflict"
MIXED = "mixed"
REGIME_LOW = "low"
REGIME_NORMAL = "normal"
REGIME_HIGH = "high"
PRICE_DECIMALS = 6


def classify_trend(close: float, ema_fast: float, ema_slow: float, adx_value: float, tcfg: dict) -> str:
    if adx_value >= tcfg["adx_trend_above"]:
        if ema_fast > ema_slow and close > ema_fast:
            return TREND_UP
        if ema_fast < ema_slow and close < ema_fast:
            return TREND_DOWN
    return TREND_RANGE


def trend_series(df: pd.DataFrame, tcfg: dict, warmup_bars: int = 0) -> pd.Series:
    """全 bar の trend を一括計算（classify_trend と同じ規則）。先頭 warmup_bars 本は range 扱い。"""
    close = df["close"]
    fast, slow = ema(close, tcfg["ema_fast"]), ema(close, tcfg["ema_slow"])
    strong = adx(df, tcfg["adx_period"]) >= tcfg["adx_trend_above"]
    up = strong & (fast > slow) & (close > fast)
    down = strong & (fast < slow) & (close < fast)
    out = pd.Series(np.select([up, down], [TREND_UP, TREND_DOWN], default=TREND_RANGE), index=df.index)
    if warmup_bars:
        out.iloc[:warmup_bars] = TREND_RANGE
    return out


def analyze_trend(df: pd.DataFrame, tcfg: dict) -> dict:
    close = df["close"]
    fast, slow = ema(close, tcfg["ema_fast"]), ema(close, tcfg["ema_slow"])
    adx_value = float(adx(df, tcfg["adx_period"]).iloc[-1])
    return {
        "trend": classify_trend(float(close.iloc[-1]), float(fast.iloc[-1]), float(slow.iloc[-1]), adx_value, tcfg),
        "adx": round(adx_value, 2),
        "close": float(close.iloc[-1]),
        "ema_fast": round(float(fast.iloc[-1]), PRICE_DECIMALS),
        "ema_slow": round(float(slow.iloc[-1]), PRICE_DECIMALS),
        "last_bar_utc": df["time"].iloc[-1].isoformat(),
    }


def alignment(direction_trend: str, signal_trend: str) -> str:
    if TREND_RANGE in (direction_trend, signal_trend):
        return MIXED
    return ALIGNED if direction_trend == signal_trend else CONFLICT


def analyze_volatility(d1: pd.DataFrame, h4: pd.DataFrame, vcfg: dict) -> dict:
    atr_d1 = atr(d1, vcfg["atr_period"])
    current = float(atr_d1.iloc[-1])
    window = atr_d1.tail(vcfg["percentile_lookback_bars"])
    percentile = float((window <= current).mean() * 100)
    if percentile < vcfg["low_percentile"]:
        regime = REGIME_LOW
    elif percentile > vcfg["high_percentile"]:
        regime = REGIME_HIGH
    else:
        regime = REGIME_NORMAL
    return {
        "atr_direction": round(current, PRICE_DECIMALS),
        "atr_signal": round(float(atr(h4, vcfg["atr_period"]).iloc[-1]), PRICE_DECIMALS),
        "atr_direction_pct_of_price": round(current / float(d1["close"].iloc[-1]) * 100, 3),
        "atr_percentile": round(percentile, 1),
        "regime": regime,
    }


def _round_level(level: dict) -> dict:
    return {**level, "price": round(level["price"], PRICE_DECIMALS)}


def analyze(symbol: str, d1: pd.DataFrame, h4: pd.DataFrame, cfg: dict) -> dict:
    min_bars = cfg["trend"]["ema_slow"] * 2
    for name, df in (("direction", d1), ("signal", h4)):
        if len(df) < min_bars:
            raise ValueError(f"{symbol} {name} timeframe の bar が足りない: {len(df)} < {min_bars}")

    direction = analyze_trend(d1, cfg["trend"])
    signal = analyze_trend(h4, cfg["trend"])
    volatility = analyze_volatility(d1, h4, cfg["volatility"])
    levels = build_levels(
        d1, h4, signal["close"], volatility["atr_direction"], cfg["levels"], cfg["levels"]["round_step"][symbol]
    )
    return {
        "symbol": symbol,
        "direction": {"timeframe": cfg["timeframes"]["direction"], **direction},
        "signal": {"timeframe": cfg["timeframes"]["signal"], **signal},
        "alignment": alignment(direction["trend"], signal["trend"]),
        "volatility": volatility,
        "levels": {side: [_round_level(l) for l in items] for side, items in levels.items()},
    }


def load_validated(base, symbol: str, timeframe: str, market_cfg: dict) -> tuple[pd.DataFrame, list[str]]:
    df = store.load_bars(base, symbol, timeframe)
    if df is None:
        raise FileNotFoundError(f"データがない: {symbol} {timeframe}。mt5-fetch skill で取得する")
    report = validate_bars(df, market_cfg["timeframe_hours"][timeframe], market_cfg)
    if not report.ok:
        raise ValueError(f"{symbol} {timeframe} のデータが破損: {report.errors}")
    return df, report.warnings


def main(argv: list[str]) -> int:
    market_cfg, cfg = load_market_config(), load_analysis_config()
    base = data_dir(market_cfg)
    symbols = argv or market_cfg["market"]["symbols"]
    results = []
    for symbol in symbols:
        d1, w1 = load_validated(base, symbol, cfg["timeframes"]["direction"], market_cfg)
        h4, w2 = load_validated(base, symbol, cfg["timeframes"]["signal"], market_cfg)
        view = analyze(symbol, d1, h4, cfg)
        view["data_warnings"] = w1 + w2
        results.append(view)
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
