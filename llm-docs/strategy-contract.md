trigger: Read before writing, changing, reviewing or backtesting any strategy under strategies/, or before importing tools/strategy.

# Strategy contract

## Layout
`strategies/<name>/`: `spec.md`, `params.toml`, `strategy.py`.
`tools.strategy.loader.load_strategy(name)` imports the module; `load_params(name)` returns `params.toml` plus shared keys `trend`, `timeframes`, `timeframe_hours` (from `config/analysis.toml` and `config/market.toml`).

## Function
```python
generate_signals(d1: DataFrame, h4: DataFrame, params: dict) -> DataFrame
```
- Inputs: closed bars only, columns `time` (UTC), `open`, `high`, `low`, `close` (+ `spread`, volumes). Same schema as `llm-docs/data-schema.md`.
- Pure: no I/O, no globals, no randomness.

## Output (one row per H4 bar, same order and `time` as `h4`)
| Column | Type | Meaning |
|---|---|---|
| time | datetime UTC | H4 bar open time |
| enter_long / enter_short | bool | open a position at the next H4 open. Never both True |
| exit_long / exit_short | bool | close an open position at the next H4 open (ignored when flat) |
| stop_distance | float | initial stop distance in price units from the fill; > 0 on entry rows, NaN otherwise |
| entry_reason | str | one line, with numbers, saying why the entry fires (non-empty on entry rows, "" otherwise). Used verbatim by the daily report |

### Optional columns (day trading; absent = market entry at the next bar open)
| Column | Meaning |
|---|---|
| entry_type | `market` (default), `stop` or `limit` |
| entry_price | order price for `stop` / `limit` (required then, > 0) |
| entry_expiry_bars | how many bars after the decision bar the pending order stays valid (required for `stop` / `limit`) |
| take_profit_distance | target distance from the planned entry (price units, > 0) |
| stop_price | absolute stop price; otherwise stop = fill -/+ `stop_distance`. `stop_distance` is still required: it is the planned risk used for sizing and the executability check |
| max_hold_bars | time stop: close at the open of the bar this many bars after the fill bar (NaN = none; must be >= 1). Backtest engine and random baseline support it (exit reason `time`). **The bot does not yet** (must be added before a scalp strategy goes to a demo account) |

Timeframes: a strategy may declare `[timeframes] direction / signal` in its `params.toml` (day trading: H1 / M15); `profile = "intraday"` injects `config/backtest.toml [intraday]` (session, flat time, news rules) into `params["intraday"]`. The argument names `d1` / `h4` then hold the direction / signal timeframe frames.

Row t is the decision at the **close** of H4 bar t. Fill: open of bar t+1. Position size comes from risk-manager using `stop_distance`.

## Look-ahead rules
- A D1 bar is usable only after `time + D1 hours`. Join with `tools.strategy.mtf.attach_closed_bars`.
- Rolling levels used for breakouts are shifted by 1.
- `tools.strategy.checks.check_no_lookahead(...)` cuts the data at several points, passes only bars closed by then, and requires identical earlier signals. Backtester must run it before any backtest and refuse the strategy if it returns problems.
- `tools.strategy.base.validate_signals(signals, h4)` checks the output contract.

## Out of scope for a strategy
Position sizing, account risk limits, news blackout, spread/swap/slippage, order routing. Those belong to risk-manager, backtester and execution-engineer.
