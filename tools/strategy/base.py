"""strategy の入出力契約。
generate_signals(d1, h4, params) -> signals
- d1 / h4 は確定済み bar のみ（time は UTC）。名前は swing 時代の名残で、d1 = 方向 TF、h4 = シグナル TF（day trading では H1 / M15）
- signals は h4 と同じ行数・同じ順序。行 t は「h4 bar t の終値時点」の判断
- 既定の約定は次の h4 bar の始値。任意列で stop / limit 注文を指定できる
- ポジションサイズは strategy の仕事ではない（risk-manager が stop_distance から決める）
- entry_reason: エントリー bar に「なぜ入るか」を 1 行で書く（数値入り）。日次レポートがそのまま使う

任意列（なければ既定動作）:
- entry_type: "market"（既定）/ "stop" / "limit"
- entry_price: stop / limit の発注価格
- entry_expiry_bars: stop / limit の有効本数（判断 bar の次の bar から数える。既定 1）
- take_profit_distance: 計画エントリーからの利確距離（価格単位）
- stop_price: 損切りの絶対価格（なければ約定価格 ∓ stop_distance）
- max_hold_bars: 約定した bar の始値から数えてこの本数後の bar の始値で時間決済する（スキャルプ用。NaN = なし）"""
import numpy as np
import pandas as pd

SIGNAL_COLUMNS = ["time", "enter_long", "enter_short", "exit_long", "exit_short", "stop_distance", "entry_reason"]
BOOL_COLUMNS = ["enter_long", "enter_short", "exit_long", "exit_short"]
OPTIONAL_COLUMNS = ["entry_type", "entry_price", "entry_expiry_bars", "take_profit_distance", "stop_price", "max_hold_bars"]
ENTRY_MARKET, ENTRY_STOP, ENTRY_LIMIT = "market", "stop", "limit"
ENTRY_TYPES = (ENTRY_MARKET, ENTRY_STOP, ENTRY_LIMIT)
PENDING_TYPES = (ENTRY_STOP, ENTRY_LIMIT)


def validate_signals(signals: pd.DataFrame, h4: pd.DataFrame) -> list[str]:
    """契約違反を文字列のリストで返す。空なら OK。"""
    errors = []
    missing = [c for c in SIGNAL_COLUMNS if c not in signals.columns]
    if missing:
        return [f"列が足りない: {missing}"]
    if len(signals) != len(h4) or not signals["time"].reset_index(drop=True).equals(h4["time"].reset_index(drop=True)):
        errors.append("signals の time が h4 と一致しない")
    for col in BOOL_COLUMNS:
        if signals[col].dtype != bool:
            errors.append(f"{col} が bool でない")
    if (signals["enter_long"] & signals["enter_short"]).any():
        errors.append("同一 bar で enter_long と enter_short が両方 True")

    entries = signals["enter_long"] | signals["enter_short"]
    stop = signals.loc[entries, "stop_distance"]
    if stop.isna().any() or (stop <= 0).any():
        errors.append("エントリー bar の stop_distance が NaN か 0 以下")

    reasons = signals.loc[entries, "entry_reason"]
    if not reasons.map(lambda r: isinstance(r, str) and bool(r.strip())).all():
        errors.append("エントリー bar の entry_reason が空（日次レポートで理由を出せない）")

    errors += _validate_optional(signals, entries)
    return errors


def _validate_optional(signals: pd.DataFrame, entries: pd.Series) -> list[str]:
    errors = []
    rows = signals.loc[entries]
    if "entry_type" in signals.columns:
        bad = ~rows["entry_type"].isin(ENTRY_TYPES)
        if bad.any():
            errors.append(f"entry_type が不正: {sorted(set(rows.loc[bad, 'entry_type']))}")
        pending = rows["entry_type"].isin(PENDING_TYPES)
        for col in ("entry_price", "entry_expiry_bars"):
            if pending.any() and col not in signals.columns:
                errors.append(f"stop/limit には {col} 列が必要")
            elif pending.any() and not (rows.loc[pending, col] > 0).all():
                errors.append(f"stop/limit のエントリー bar の {col} が NaN か 0 以下")
    if "take_profit_distance" in signals.columns:
        tp = rows["take_profit_distance"].dropna()
        if (tp <= 0).any():
            errors.append("take_profit_distance が 0 以下")
    if "max_hold_bars" in signals.columns:
        hold = rows["max_hold_bars"].dropna()
        if (hold < 1).any():
            errors.append("max_hold_bars が 1 未満")
    if "stop_price" in signals.columns:
        sp = rows["stop_price"]
        if sp.notna().any() and not np.isfinite(sp.dropna()).all():
            errors.append("stop_price が有限値でない")
    return errors
