trigger: Read before producing or consuming a technical-analyst market view, or before importing from tools/analysis.

# Market view schema (`python -m tools.analysis.report`)

Prints a JSON list, one object per symbol:
```json
{
  "symbol": "XAUUSD",
  "direction": {"timeframe": "D1", "trend": "up|down|range", "adx": 0.0, "close": 0.0, "ema_fast": 0.0, "ema_slow": 0.0, "last_bar_utc": "ISO-8601"},
  "signal":    {"timeframe": "H4", "...same fields..."},
  "alignment": "aligned | conflict | mixed",
  "volatility": {"atr_direction": 0.0, "atr_signal": 0.0, "atr_direction_pct_of_price": 0.0, "atr_percentile": 0.0, "regime": "low|normal|high"},
  "levels": {
    "support":    [{"price": 0.0, "kind": "pivot_cluster|prev_day|prev_week|round_number", "touches": 1, "label": "..."}],
    "resistance": [...]
  },
  "data_warnings": []
}
```
Levels are sorted nearest first. `support` is below the H4 close, `resistance` at or above it.

## Importable functions (reuse in backtests)
`tools.analysis.indicators`: `ema`, `atr`, `adx`, `pivots`. All use only past bars, except that `pivots` confirms a pivot after `pivot_window` later bars.
`tools.analysis.report.analyze(symbol, d1, h4, cfg)` is pure: pass dataframes sliced up to time t to get the view as of t.

## Rules
- Input bars come from `data/` (see `llm-docs/data-schema.md`) and must pass `validate_bars`; corrupt data raises.
- Parameters: `config/analysis.toml`. Do not hardcode periods or thresholds.
- The analyst reports; it does not size positions, set stops or place orders.
