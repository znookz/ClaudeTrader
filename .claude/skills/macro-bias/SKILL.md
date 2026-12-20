---
name: macro-bias
description: Score the macro backdrop for gold (real yield, USD, 2Y yield, Fed funds) as bullish/neutral/bearish with per-series reasons. Use when a trade plan needs the fundamental bias for XAUUSD.
---

# macro-bias

```
.venv\Scripts\python.exe -m tools.news.macro
```

## Preconditions
- `FRED_API_KEY` in `.env` (see event-calendar).

## Behavior
- Series, weights, lookback and thresholds: `[macro]` in `config/events.toml`.
- Each series: change over `lookback_days`, below `neutral_below` counts as no signal; otherwise signed by `gold_effect` (rising real yield / USD / rates = bearish for gold).
- Score = weighted average of signals in [-1, 1]. Above `bullish_above` = bullish, below `bearish_below` = bearish, else neutral.
- Stale series (older than `max_staleness_days`) appear in `warnings`.

## Reporting
Give the bias, the score, and which series drove it. This is a backdrop for swing direction, not an entry signal. State that it is a rules-based score, not a forecast.
