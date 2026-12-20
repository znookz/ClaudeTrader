---
name: backtest-run
description: Backtest a strategy on stored XAUUSD/EURUSD data with spread, slippage, swap and news blackout, and report whether pre-set criteria are met. Use after any strategy is written or changed, and before it is trusted.
---

# backtest-run

```
.venv\Scripts\python.exe -m tools.backtest.run <strategy> <SYMBOL>
.venv\Scripts\python.exe -m tools.backtest.run <strategy> <SYMBOL> --holdout
```
Schema and field meanings: `llm-docs/backtest-schema.md`. Settings and thresholds: `config/backtest.toml`.

## What the run does
1. Refuses to run if `check_no_lookahead` or `validate_signals` fails.
2. Simulates H4 fills at the next open: buys at ask, sells at bid, slippage as a multiple of spread, stop gaps filled at the open, swap per rollover (triple on the broker's 3-day swap weekday), entries skipped inside the news blackout window.
3. In-sample = first `in_sample_fraction` of bars. Reports metrics, per-period consistency, cost x2 stress, parameter sensitivity, and the EURUSD control.
4. `--holdout` evaluates the last part, once. Each run is logged in `backtests/holdout_log.json`.
5. Writes `backtests/<strategy>/<SYMBOL>_<time>.json` and `..._trades.csv`.

## Reporting rules
- Quote `verdict.status` and every line of `verdict.fails` and `verdict.warnings`. Do not soften them.
- Statuses: `FAIL`, `IN_SAMPLE_PASSED_HOLDOUT_NOT_RUN`, `CRITERIA_MET`. None means "profitable"; `CRITERIA_MET` only means the pre-set criteria held on this data.
- State the assumptions (fill model, costs, swap source, blackout applied or not).
- Missing `data/events/events.json` means no news blackout; the strategy cannot pass.
- Swap mode other than points fails loudly; ask the user for manual swap values instead of guessing.

## Trades for reports
Pass `..._trades.csv` to the `daily-report` skill.
