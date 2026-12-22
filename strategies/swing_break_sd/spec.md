# swing_break_sd - swing-line break entry with supply/demand zones for the stop and target (trial 19)

Status: **FAILED in-sample (2026-12-22); running on demo by user decision for data collection only.** Spec, params and code committed (`8ca5c3a`) before the run; holdout never opened. Definitions are Claude's translation of the user's request; not tuned afterwards.

## The user's request
After `swing_break` (trial 18, failed): "find supply/demand zones and use them for the TP and SL."

## What stays the same as `swing_break`
H1 swing trend (HH+HL / LH+LL), M15 swing line (most recent confirmed swing high for longs / swing low for shorts, at most 96 bars old), entry at the next M15 open after the first close beyond the line + 0.1 x ATR(14), each line fires once, session 00:00-19:00 UTC, flat 20:45, news rules, one position at a time. Only the stop and target change.

## Supply / demand zones (closed M15 bars)
- **Impulse bar**: |close - open| >= `impulse_body_atr` (1.5) x ATR(14) of the previous bar.
- **Base**: up to `base_max_bars` (3) consecutive bars immediately before the impulse bar whose bodies are <= `base_body_atr` (0.5) x ATR; at least one bar is required, otherwise no zone.
- **Demand zone** (bullish impulse): [lowest low, highest high] of the base. **Supply zone** (bearish impulse): the same range for a bearish impulse. The zone exists from the close of the impulse bar.
- **Valid** until a bar closes beyond its far edge (demand: close < zone low; supply: close > zone high) or it is older than `zone_max_age_bars` (288 = 3 days). Touching the zone does not invalidate it.

## Stop and target
- **Stop (long)**: below the nearest valid demand zone that lies entirely below the entry price (largest zone high < close): `zone low - sl_buffer_atr (0.1) x ATR`. Short: above the nearest supply zone entirely above price. No such zone => no trade (the swing-low stop of trial 18 is not used).
- Stop distance must lie in [`min_stop_atr` 1.0, `max_stop_atr` 3.0] x ATR, else no trade.
- **Target (long)**: just below the nearest valid supply zone entirely above the price: `zone low - tp_buffer_atr (0.1) x ATR`. If no such zone, or it is farther than `max_rr` (3.0) x risk, the target is `max_rr` x risk. If the resulting reward is below `min_rr` (1.0) x risk, no trade. Short: mirrored with the nearest demand zone below.
- Risk, reward and the entry price use the close of the breaking bar (planned); the fill is the next open.

## Parameters (`params.toml`)
As `swing_break` plus `impulse_body_atr` 1.5, `base_max_bars` 3, `base_body_atr` 0.5, `zone_max_age_bars` 288, `tp_buffer_atr` 0.1, `min_rr` 1.0, `max_rr` 3.0. `rr` is not used. Conventional values; not optimized.

## Pre-registered criteria (fixed before the run)
Standard criteria of `config/backtest.toml [criteria]` on the same 4.2-year M15 in-sample window as the other recent trials (min 30 trades, PF >= 1.2, drawdown within `risk.toml`, >= 60% profitable slices, >= 60% positive parameter neighbours, random-baseline p <= 0.05, cost x2 PF >= 1.0, EURUSDm control reported) plus the side check (BUY and SELL each net positive). No relaxation, no rescue variant. Holdout stays unopened unless every in-sample criterion passes.

## Expected failure modes
- The entry has no measured edge (trial 18: gross -27R, worse than random). Better stops and targets change the payoff shape and the stop distance, not the direction of the entries; a random-entry baseline with the same stops and targets is exactly what the p-value tests.
- Zones are numerous on M15 (every strong candle makes one), so "nearest zone" is often just the previous candle cluster: stops become arbitrary, targets close.
- Few signals may remain after the zone, stop-range and reward filters.

## What would falsify it
Any criterion above failing, or random entries with the same zone-based stops and targets doing as well.

## Selection note (data-snooping)
Trial 19 on the same gold history (18 variants tried, none passed), a direct follow-up to a failed trial at the user's request, not an independent hypothesis. The supply/demand definition (base + impulse) is Claude's, as for the earlier order-block setup.

## Result (in-sample, XAUUSDm M15, 2022-09-27 to 2025-09-15; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 122 / 27.0% (exits: stop 69, target 13, flat 40) |
| Net R / per trade | **-28.0R / -0.230R** |
| Gross R / avg cost | -19.4R / 0.070R |
| Profit factor / at 2x costs | 0.642 / 0.526 |
| Max drawdown | 28.17% (limit 10%) |
| Profitable time slices / positive parameter neighbours | 20% / 0% |
| Random baseline | **p = 0.8982** (random entries with the same zone stops and targets: -0.068R per trade) |
| EURUSDm control PF | 0.626 |
| Side check | BUY -4.5R (66), SELL -23.5R (56) |
| By entry hour (descriptive) | 00:00-07:00 45 trades -6.4R; 07:00-19:00 77 trades -21.6R |

- Failed the criteria (PF, drawdown, slices, sensitivity, random baseline, stress, side check); retired, no variants. Signal funnel (before any result was read): 6073 breaks, 4542 blocked by session/trend, 378 without a demand/supply zone for the stop, 955 with a stop outside 1-3 ATR, 19 with too small a reward; 179 signals, 122 traded. Zone targets were used on only 38 signals (10 capped at 3R).
- Zone-based stops and targets improved the cost drag (0.07R vs 0.08R) and the gross loss per trade (-0.16R vs -0.12R is not better), but did not create an edge: the entry decides, and random entries with the same zones do about as well (-0.068R).
- Running it on demo is the user's decision (their own style as a signal program). Expected signal frequency is low: about 0.1 trades per day.
