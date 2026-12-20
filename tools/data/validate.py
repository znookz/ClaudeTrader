from dataclasses import dataclass, field

import pandas as pd

PRICE_COLUMNS = ["open", "high", "low", "close"]


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_bars(df: pd.DataFrame, timeframe_hours: float, cfg: dict) -> ValidationReport:
    """df は time(UTC) / open / high / low / close / spread 列を持つ。
    errors = データ破損（使用不可）、warnings = 要確認。"""
    rep = ValidationReport()
    vcfg = cfg["validation"]

    if df.empty:
        rep.errors.append("データが空")
        return rep

    n_dup = int(df["time"].duplicated().sum())
    if n_dup:
        rep.errors.append(f"time 重複 {n_dup} 件")

    if not df["time"].is_monotonic_increasing:
        rep.errors.append("time が昇順でない")

    n_nonpos = int((df[PRICE_COLUMNS] <= 0).any(axis=1).sum())
    if n_nonpos:
        rep.errors.append(f"価格が 0 以下の bar {n_nonpos} 件")

    bad_ohlc = (
        (df["high"] < df[["open", "close", "low"]].max(axis=1))
        | (df["low"] > df[["open", "close", "high"]].min(axis=1))
    )
    if bad_ohlc.any():
        rep.errors.append(f"OHLC 不整合 {int(bad_ohlc.sum())} 件")

    _check_gaps(df, timeframe_hours, vcfg, rep)
    _check_spread(df, vcfg, rep)
    return rep


def _check_gaps(df: pd.DataFrame, timeframe_hours: float, vcfg: dict, rep: ValidationReport) -> None:
    times = df["time"].reset_index(drop=True)
    delta_h = times.diff().dt.total_seconds() / 3600
    prev_weekday = times.shift(1).dt.day_of_week

    long_gap = delta_h > vcfg["max_gap_hours"]
    if long_gap.any():
        rep.warnings.append(f"{vcfg['max_gap_hours']}h 超のギャップ {int(long_gap.sum())} 件")

    # 週内（月〜木開始）で bar が欠けている疑い
    threshold = max(timeframe_hours * vcfg["missing_bar_multiple"], vcfg.get("daily_break_allow_hours", 0))
    missing = (delta_h > threshold) & (prev_weekday <= 3) & ~long_gap
    if missing.any():
        rep.warnings.append(f"週内の bar 欠損疑い {int(missing.sum())} 件")


def _check_spread(df: pd.DataFrame, vcfg: dict, rep: ValidationReport) -> None:
    if "spread" not in df.columns:
        rep.warnings.append("spread 列がない")
        return
    median = df["spread"].median()
    if median <= 0:
        rep.warnings.append("spread の中央値が 0 以下")
        return
    outliers = df["spread"] > median * vcfg["spread_outlier_multiple"]
    if outliers.any():
        rep.warnings.append(f"spread 外れ値 {int(outliers.sum())} 件（中央値 {median:g} の {vcfg['spread_outlier_multiple']} 倍超）")
