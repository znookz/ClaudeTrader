---
name: mt5-fetch
description: Fetch or update XAUUSD/EURUSD price bars and contract specs from MetaTrader 5 into data/. Use when data is missing, stale, or the user asks to refresh market data.
---

# mt5-fetch

Run from the repo root with the project venv:

```
.venv\Scripts\python.exe -m tools.data.update
```

## Preconditions
- MT5 terminal is installed, running, and logged in to a demo account (or `MT5_*` set in `.env`).
- `config/market.toml` has `broker.server_timezone` filled in. If empty, ask the user; do not guess.

## Behavior
- Symbols, timeframes, history length come from `config/market.toml`. Do not hardcode them.
- Incremental: resumes from the last stored bar; first run pulls `history_years`.
- Still-forming bar is dropped. Times are converted from broker server time to UTC.
- Output: `data/<SYMBOL>/<TF>.parquet`, `data/<SYMBOL>/symbol_info.json` (contract size, tick value, swap).
- Each series is validated before writing (see data-validate). A series with errors is not written.

## After running
Report per series: bar count, warnings, errors. State problems directly. Schema: `llm-docs/data-schema.md`.
