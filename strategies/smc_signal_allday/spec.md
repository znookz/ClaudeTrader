# smc_signal_allday - smc_signal with entries from 00:00 UTC (trial 17)

Status: **SPEC ONLY, not yet run** (written 2026-12-22, before the run).

Identical to `strategies/smc_signal/spec.md` (trend + RSI + CHoCH/OB or FVG) except `[intraday] session_start_utc = "00:00"` (was 07:00): entries 00:00-19:00 UTC; `last_entry_utc` 19:00 and `flat_time_utc` 20:45 are unchanged because gold has a daily break around 21:00-22:00 UTC and positions are not held through it (19:00-24:00 UTC stays excluded). Requested by the user ("trade all day, do not wait for the session"). Criteria: the standard ones of `config/backtest.toml [criteria]` plus the side check, no variants; holdout unopened. Selection note: trial 17; the parent failed (PF 0.71, p = 0.56) and the Asian hours lost in both earlier all-day tests (`smc_fvg_allday`: -36.6R on 239 trades), so a fail is expected. Running it on demo is a user decision for data collection.
