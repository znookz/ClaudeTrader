---
name: daily-report
description: Produce a per-day trading report (number of entries, profit/loss per day, and the reason each trade was entered) from a trades CSV, in Thai. Use when the user asks for a daily summary of backtest, demo or live trading.
---

# daily-report

```
.venv\Scripts\python.exe -m tools.report.daily <trades.csv> --date 2024-03-05
.venv\Scripts\python.exe -m tools.report.daily <trades.csv> --from 2024-03-01 --to 2024-03-31
```
Input schema: `llm-docs/journal-schema.md`. Settings (display timezone, output folder): `config/report.toml`.
Output: Markdown printed and saved under `journal/reports/`.

## Per day the report shows
- trades opened (count), trades closed (count, wins/losses)
- result of trades **closed** that day, in R and as approx. % of equity (R x risk per trade); real money if a `pnl` column exists
- for each opened trade: time, side, price, stop distance, **reason for entry** (`entry_reason`, written by the strategy) and optional market `context`
- for each closed trade: entry to exit, exit reason (stop / signal / end of data), result in R, cost in R

## Sources
- Backtest: `backtests/<strategy>/<SYMBOL>_<time>_trades.csv`
- Demo/live: `journal/trades.csv`, written by the execution bot (same columns, `source` = demo or live)

## Rules
- Language of the report is Thai. Numbers come from the CSV; do not add reasons the CSV does not contain. If `entry_reason` is empty, say so.
- Say clearly when numbers are simulated (`source=backtest`): R and % are based on assumed risk per trade, not an account.
- Days are cut in `display_timezone`; mention it in the summary.
- After the report, add at most 3 observations (e.g. clusters of stop-outs, entries against macro bias) labeled as observations, not advice.
