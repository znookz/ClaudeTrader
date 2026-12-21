# smc_fvg_allday - smc_fvg with the Asian session added (trial 15)

Status: **RETIRED (failed in-sample, 2026-12-22)**. Spec and criteria were written and committed (`ee6ddca`) before any run. Holdout never opened.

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

## Run log
- **First run (`XAUUSDm_20261221T170101Z`) is INVALID and must not be read.** It matched `smc_fvg` to the last digit (242 trades, 0 trades before 07:00) because the backtest harness took the flat/blackout times from the global `config/backtest.toml [intraday]` while the strategy gate used `params["intraday"]`: every Asian-session order was cancelled as "flat". That is a harness bug, not a result. Fixed (`protocol.sim_config`: params' `[intraday]` wins; strategies without one are unchanged, `smc_fvg` re-run gives identical numbers). No rule or parameter of the spec was changed.
- **Second run (`XAUUSDm_20261221T170229Z`) is the result.**

## Result (in-sample, XAUUSDm M15, 2024-11 to 2026-05; news calendar and random baseline applied; holdout untouched)
| Item | smc_fvg (07-19) | smc_fvg_allday (00-19) |
|---|---|---|
| Trades / win rate | 242 / 38.4% | 400 / 35.0% |
| Net R / per trade | +12.2R / +0.050R | **-9.1R / -0.023R** |
| Gross R / avg cost | +27.1R / 0.062R | +16.3R / 0.064R |
| Profit factor / at 2x costs | 1.081 / 0.886 | **0.966 / 0.801** |
| Max drawdown | 16.8% | 26.7% (limit 10%) |
| Profitable time slices | - | 40% (needs 60%) |
| Parameter variants positive | - | 7% (needs 60%) |
| Random baseline | p = 0.026 | **p = 0.084** (random mean -0.112R) |
| EURUSDm control PF | 0.677 | 0.621 |
| Side check | BUY +26.1R, SELL -13.9R | BUY +19.2R, SELL -28.3R |

- **Failed** 6 of the criteria: PF, drawdown, time slices, cost stress, parameter neighbours, random baseline; the side check also fails (SELL negative). Per the pre-registered rule it is retired; no variant.
- Descriptive split by entry hour (read after the fact, not a criterion): 00:00-07:00 = 140 trades, -8.7R (-0.062R per trade), BUY -2.6R, SELL -6.1R; 07:00-19:00 = 254 trades, -2.1R. The Asian hours added trades with a negative result and nothing the data supports keeping. Do not conclude "07-19 is good": that part was +12.2R in the `smc_fvg` run and -2.1R here, because extra Asian orders change which later signals can be taken (one position/order at a time). The difference between the two is noise-sized, which is itself the finding: the +12R of `smc_fvg` is not robust to a small change of the entry set.
- **Decision**: "trade all day" is not adopted. The bot keeps `smc_fvg` hours; that strategy itself still fails its criteria, and running it is a user override for demo data collection.
