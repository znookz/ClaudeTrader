# smc_fvg_allday - smc_fvg with the Asian session added (trial 15)

Status: **SPEC ONLY, not yet run** (written 2026-12-22, before any run). Definitions are not tuned afterwards.

## Question
`smc_fvg` trades 07:00-19:00 UTC only. Does adding the Asian session (entries from 00:00 UTC) give a strategy that meets the standard criteria? Motivation: the user wants more signals ("trade all day"). Motivation is not evidence; the test below decides.

## Rules
Identical to `strategies/smc_fvg/spec.md` (FVG definition, H1 bias, limit at the gap midpoint valid 16 bars, stop beyond the impulse candle, 2R target, news rules, executability filter). The **only** change is `[intraday] session_start_utc = "00:00"` (was "07:00") in `params.toml`.
- Entries: candle-3 close between 00:00 and 19:00 UTC. `last_entry_utc` stays 19:00 and `flat_time_utc` stays 20:45.
- Why not 24 hours: gold has a daily break around 21:00-22:00 UTC (rollover 21:00 in the backtest config; the break is at 22:00 UTC in winter, 21:00 in summer). Positions are not held through it (gap and swap risk are not modeled by this test). So "all day" here means 00:00-19:00 UTC, 19 of 24 hours; 19:00-24:00 stays excluded.
- Costs use the real per-bar spread, so the wider Asian spread is already in the result.

## Pre-registered criteria (fixed before the run)
Exactly those in `config/backtest.toml [criteria]` and used for `smc_fvg`: min trades 30, PF >= 1.2, max drawdown within `config/risk.toml` limit, >= 60% profitable time slices, >= 60% positive parameter neighbours, random-baseline p <= 0.05, cost-stress PF >= 1.0, EURUSDm control reported, plus the side check (BUY and SELL each positive). Same in-sample window as before; holdout stays unopened unless every in-sample criterion passes. No relaxation and no variant: a different session start, "Asia only", or a longer window is a new trial.

## Reported, not a criterion (descriptive only)
Trades split by entry hour (00:00-07:00 vs 07:00-19:00), and the 07:00-19:00 part compared with the `smc_fvg` result. These splits are read after the fact and must not be used to choose a window (that would be a new trial).

## Expected failure modes
- The Asian session has wide spreads and thin liquidity relative to the 5 USD stops: cost per trade in R rises.
- FVG sizes are measured in ATR, so quiet Asian candles may produce many small gaps that are cheap to stop out (the executability filter removes gaps with stops under 5x spread).
- The 07:00-19:00 result was already marginal (PF 1.03-1.08, SELL negative). If the added hours are no better than that, the total cannot pass.

## What would falsify it
Any pre-registered criterion failing. If it fails, the bot stays on `smc_fvg` hours (itself failing; running it is a user override for data collection) and "trade all day" is not adopted.

## Selection note (data-snooping)
Trial 15 of the multiple-testing tally: 11 variants retired earlier plus the three unrun M5 specs (trials 12-14), counted as spent. Same gold history as all earlier trials, and almost the same trades as `smc_fvg` (the 07:00-19:00 trades are a subset), so this is not an independent test: a pass would be weak evidence, and a result near `smc_fvg`'s is expected.
