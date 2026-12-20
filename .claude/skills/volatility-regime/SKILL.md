---
name: volatility-regime
description: Report ATR on D1 and H4, ATR as percent of price, and whether current volatility is low/normal/high versus the past year. Use for stop-distance context and to flag abnormal conditions.
---

# volatility-regime

The `volatility` section of the market view:

```
.venv\Scripts\python.exe -m tools.analysis.report XAUUSD
```

## Fields
- `atr_direction` (D1), `atr_signal` (H4): Wilder ATR, period `volatility.atr_period`.
- `atr_percentile`: rank of the current D1 ATR within the last `percentile_lookback_bars` bars.
- `regime`: `low` below `low_percentile`, `high` above `high_percentile`, else `normal`.

## Use
- Give risk-manager and strategy-developer the ATR values for stop sizing. You do not choose stop size or position size.
- `high` regime: say so explicitly; wider stops mean smaller size, which is risk-manager's call.
