---
name: trend-structure
description: Classify trend on D1 (direction) and H4 (signal) as up/down/range using EMA 50/200 and ADX, and report whether the two timeframes are aligned. Use for the directional bias of a swing trade.
---

# trend-structure

```
.venv\Scripts\python.exe -m tools.analysis.report XAUUSD
```
(no symbol = all symbols in `config/market.toml`). Output is a market view, see `llm-docs/analysis-schema.md`.

## Rules (all values in `config/analysis.toml`)
- `up`: ADX >= `adx_trend_above`, EMA fast > EMA slow, close > EMA fast. `down` is the mirror. Anything else is `range`.
- `alignment`: `aligned` (same non-range trend), `conflict` (opposite), `mixed` (either is range).
- Needs at least 2 x `ema_slow` bars per timeframe; fewer is an error, not a guess.

## Preconditions
- Data in `data/` from mt5-fetch. Missing or corrupt data fails loudly; tell the user to run mt5-fetch.

## Reporting
State D1 trend, H4 trend, alignment, ADX values and last bar time. `conflict` and `mixed` mean low conviction; say so. Never claim a trend continues.
