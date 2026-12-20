trigger: Read before writing or reading trade logs (journal/trades.csv, backtests/*_trades.csv) or producing a daily report.

# Journal / trade log schema

One row per closed trade. Same columns for backtest, demo and live.

| Column | Type | Note |
|---|---|---|
| entry_time, exit_time | ISO-8601 with timezone | UTC |
| side | int | 1 long, -1 short |
| entry_price, exit_price | float | actual fills |
| stop_distance | float | initial stop distance (price units) |
| net_r | float | result in R after all costs |
| cost_r | float | spread + slippage + swap + commission, in R |
| exit_reason | str | `stop`, `signal`, `end_of_data` (bot may add others) |
| entry_reason | str | one line with numbers, from the strategy's `entry_reason` |
| symbol, strategy, source | str | `source` = backtest, demo or live |
| context | str, optional | market context at entry, e.g. `event_risk=clear; macro=bullish(0.5); D1/H4 aligned` |
| pnl | float, optional | real account money (demo/live only) |

Rules:
- `journal/trades.csv` is written by execution-engineer's bot (append only). Never edit rows by hand.
- Daily report: `python -m tools.report.daily <csv> --date YYYY-MM-DD`; output in `journal/reports/`.
- A day's result = trades **closed** that day; trades **opened** that day are listed with their reason.
