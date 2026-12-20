"""strategy の入出力契約。
generate_signals(d1, h4, params) -> signals
- d1 / h4 は確定済み bar のみ（time は UTC）
- signals は h4 と同じ行数・同じ順序。行 t は「H4 bar t の終値時点」の判断
- 約定は backtester / bot が次の H4 bar の始値で行う
- ポジションサイズは strategy の仕事ではない（risk-manager が stop_distance から決める）
- entry_reason: エントリー bar に「なぜ入るか」を 1 行で書く（数値入り）。日次レポートがそのまま使う"""
import pandas as pd

SIGNAL_COLUMNS = ["time", "enter_long", "enter_short", "exit_long", "exit_short", "stop_distance", "entry_reason"]
BOOL_COLUMNS = ["enter_long", "enter_short", "exit_long", "exit_short"]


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
    return errors
