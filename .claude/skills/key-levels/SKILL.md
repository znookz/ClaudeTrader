---
name: key-levels
description: List the nearest support and resistance levels (clustered swing pivots, previous day/week high-low, round numbers) around the current price. Use for entry zones, stop placement context and target selection.
---

# key-levels

Same command as trend-structure; the `levels` section of the market view:

```
.venv\Scripts\python.exe -m tools.analysis.report XAUUSD
```

## Level sources
- `pivot_cluster`: swing highs/lows from D1 and H4, merged when within `cluster_atr_multiple` x D1 ATR. `touches` = how many pivots merged (more = stronger).
- `prev_day`, `prev_week`: high/low of the last closed day / previous ISO week.
- `round_number`: nearest multiples of `levels.round_step.<SYMBOL>` above and below.

## No look-ahead
A pivot is confirmed only after `pivot_window` later bars, so the newest bars never form pivots. Do not "improve" this: backtests reuse the same functions.

## Reporting
Give the nearest 2 support and 2 resistance with kind, touches, and distance in ATR. Levels are context, not signals.
