# macro_day - one trade per day in the direction of the macro score (trial 21)

Status: **pre-registered, not run yet**.

## Hypothesis
Gold's daytime move (07:00-20:45 UTC) follows the 30-day change in real yields, USD and short rates: falling yields/USD -> gold rises, and the reverse. First hypothesis here whose direction does not come from the gold chart. No chart pattern is added: a trigger would hide whether the macro direction itself has value.

## Prior evidence (against it)
- `backtests/screens/screen3.py` (about 10 years, daily): real yield had no predictive power (t 0.3-0.8); USD index 20d/20d t = 2.15, best of 6 looks. That screen lagged the USD index by one day although it is published weekly, so the 2.15 may contain look-ahead.
- The multi-day effect, if any, is mostly earned overnight as well; this strategy is flat at night. Expected result: FAIL. The user chose the test on 2026-12-22.

## Rules
- **Score**: `tools.news.macro` scoring with the series, weights and neutral bands of `config/events.toml [macro]` (DFII10 weight 2; DTWEXBGS, DGS2, DFF weight 1), change over 30 days. Score > 0.25 -> long; < -0.25 -> short; otherwise no trade.
- **Point-in-time data**: an observation is used from 00:00 UTC two business days after its date; DTWEXBGS (weekly H.10 release, Monday) from the Wednesday after its week. No trade if any series is missing or its newest usable value is older than 16 days. Data are the current FRED vintage (later revisions are not undone; small for these series).
- **Entry**: market at the open after 07:00 UTC, at most one per day.
- **Stop**: 3.0 x ATR(24) on H1 (median about 20 USD, so cost is about 0.1R). No target; flat 20:45 UTC. Shared news rules (closed 15 minutes before a high-impact release).

## Parameters
`macro_lookback_days` 30, `score_threshold` 0.25 (existing config values), `atr_period` 24, `stop_atr_multiple` 3.0, `entry_time_utc` 07:00. Conventional, not optimized.

## Pre-registered criteria
1. Standard criteria of `config/backtest.toml [criteria]`, 4.2-year M15 in-sample window, EURUSDm control reported (same sign expected: USD/yields up -> EURUSD down).
2. Side check: BUY and SELL each net positive.
3. Direction check (`backtests/screens/macro_day_shift.py`): same days, time and stops with the direction series circularly shifted by at least 30 trades; p <= 0.05, and the macro direction must beat always-long (gold rose strongly, so a long bias alone is not an edge).

No relaxation, no rescue variant. Holdout stays closed unless all of the above pass.

## Selection note
Trial 21 on the same gold history (20 variants tried, none passed).
