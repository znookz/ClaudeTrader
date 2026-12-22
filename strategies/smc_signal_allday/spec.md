# smc_signal_allday - smc_signal with entries from 00:00 UTC (trial 17)

Status: **FAILED in-sample (2026-12-22); running on demo by user decision for data collection only.** Spec committed before the run; holdout never opened.

Identical to `strategies/smc_signal/spec.md` (trend + RSI + CHoCH/OB or FVG) except `[intraday] session_start_utc = "00:00"` (was 07:00): entries 00:00-19:00 UTC; `last_entry_utc` 19:00 and `flat_time_utc` 20:45 are unchanged because gold has a daily break around 21:00-22:00 UTC and positions are not held through it (19:00-24:00 UTC stays excluded). Requested by the user ("trade all day, do not wait for the session"). Criteria: the standard ones of `config/backtest.toml [criteria]` plus the side check, no variants; holdout unopened. Selection note: trial 17; the parent failed (PF 0.71, p = 0.56) and the Asian hours lost in both earlier all-day tests (`smc_fvg_allday`: -36.6R on 239 trades), so a fail is expected. Running it on demo is a user decision for data collection.

## Result (in-sample, XAUUSDm M15, 2022-09-27 to 2025-09-15; holdout untouched)
506 trades, win rate 30.6%, net **-94.0R (-0.186R per trade)**, gross -15.3R, PF 0.749 (0.451-level at 2x costs: 0.479), max drawdown 65.3% (limit 10%), random baseline p = 0.3812 (random mean -0.2036R). BUY -62.8R, SELL -31.3R. By entry hour (descriptive): 00:00-07:00 167 trades -14.4R; 07:00-19:00 339 trades -79.6R. Failed 6 criteria; retired, no variants. Adding the Asian hours added losses again (as for `smc_fvg_allday`). Demo run is data collection only; expected about -0.19R per trade.
