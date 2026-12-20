trigger: Read before running, changing or interpreting a backtest, or before reading files under backtests/.

# Backtest schema

## Fill model (`tools/backtest/engine.py`)
- Signal at H4 bar t close -> fill at bar t+1 open. Bar prices are bid. Long buys at ask (bid + spread), sells at bid. Short sells at bid, buys at ask.
- Spread per bar from the `spread` column (points) x symbol `point`. Slippage = multiple of that bar's spread (`config/backtest.toml [costs]`).
- Stop: long triggers when bar low <= stop; short when bar high + spread >= stop. Same-bar order unknown, so touched = stopped. If the bar opens beyond the stop, fill at the open (gap).
- Swap: charged per rollover instant (`rollover_hour_utc`, Mon-Fri), x3 on the broker's `swap_rollover3days` weekday. Source: `symbol_info.json` (points mode) or manual `[costs.swap_manual.<SYMBOL>]`.
- Pending orders (day trading): a buy stop fills when the ask high reaches the price (gap: at the open); a sell stop when the bid low reaches it; a limit fills only when price trades through its level by `limit_penetration_spread_multiple` x spread (touch alone does not fill). Expired, blocked or flat bars cancel the order. No take-profit check on the bar where a limit order filled (intrabar order unknown). If stop and target are both touched in one bar, the stop wins. A fill already beyond the stop is skipped.
- `[intraday]` profile: entries only inside the session, everything flat at `flat_time_utc`, no entries around high-impact events and positions closed before them. Signals whose stop is wider than the minimum lot allows at the configured capital/risk, or narrower than `min_stop_spread_multiple` x spread (same rule as risk-manager), are skipped and counted in the report's `executability` block.
- Entries are skipped when the fill bar is inside a news blackout window (`data/events/events.json`, high impact, `config/events.toml`).
- One position at a time; entry signals while in a position are ignored. Open position is closed at the last bar's close (`end_of_data`).
- Results are in **R** (multiples of the initial stop distance). Equity/drawdown % assume `risk_per_trade_pct` per trade and are indicative only.

## Trades table (CSV and engine output)
`entry_time, exit_time, side (1 long / -1 short), entry_price, exit_price, stop_distance, gross_r, cost_r, net_r, swap_charges, exit_reason (stop|signal|end_of_data), bars_held, entry_reason` plus `symbol, strategy, source` in the CSV.
`cost_r = gross_r - net_r` (spread, slippage, swap, commission).

## Report JSON (`backtests/<strategy>/<SYMBOL>_<time>.json`)
`strategy, symbol, params, params_hash, data{...}, assumptions{...}, in_sample{metrics}, consistency[{start,end,trades,net_r}], profitable_window_share, stress{metrics}, sensitivity{variants[], positive_share}, controls{SYMBOL: metrics}, holdout{run, metrics, previous_runs}, verdict{status, fails[], warnings[]}`.
Metrics: `trades, win_rate, expectancy_r, total_r, profit_factor, max_drawdown_r, max_drawdown_pct, final_equity_multiple, avg_cost_r, gross_total_r, avg_bars_held, stopped_out_share`.

## Random baseline (`tools/backtest/baseline.py`, report key `random_baseline`)
Question answered: is the in-sample expectancy distinguishable from random entries that keep the same risk structure?
- Random runs (`[baseline] runs`, `seed` in `config/backtest.toml`) keep the strategy's trade count, long/short mix, the empirical stop-distance distribution, the target multiple (median take_profit/stop) or, when the strategy has no target, the empirical holding time; same costs, executability caps, session and news rules. Only the entry timing is random (market entries, uniform over bars the strategy could trade, after its first trade).
- Output: `strategy{trades, expectancy_r, total_r, profit_factor}`, `random{expectancy_r_mean/std/p05/p95, profit_factor_mean, trades_mean}`, `p_value` (one-sided: share of random runs with expectancy >= the strategy's, +1 corrected), `z_score`, or `skipped` (fewer than `min_trades` strategy trades).
- Criterion: `p_value <= criteria.max_random_baseline_p_value` (0.05). `skipped` only warns (the trade-count criterion already fails).
- Reading it: a large p means the result is what luck plus the same stops/targets would give. A small p is necessary, not sufficient: several strategies were tried on the same data, so one p < 0.05 among N tries is expected by chance about N x 5% of the time.
- Limit: random stop distances are not tied to the volatility at the time of entry.

## Verdict
`FAIL` | `IN_SAMPLE_PASSED_HOLDOUT_NOT_RUN` | `CRITERIA_MET`. Thresholds: `config/backtest.toml [criteria]`. The drawdown limit and the risk per trade come from `config/risk.toml`: a backtest drawdown above `max_drawdown_pct` means the team would have halted, so it fails.

## Rules
- Run `check_no_lookahead` first (the protocol does).
- `backtests/holdout_log.json` records every holdout look. Do not delete entries.
