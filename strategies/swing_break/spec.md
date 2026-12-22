# swing_break - the user's style: trend, swing points, resistance line, enter on the break (trial 18)

Status: **FAILED in-sample (2026-12-22)**. Spec, params and code committed (`e9ccc61`) before the run; holdout never opened. Definitions are Claude's translation of the user's description; not tuned afterwards.

## The user's description
"Look at the trend (up or down), use swing highs and swing lows to see the turning points, draw the resistance line, wait for the break; if the chart breaks it, enter."

## Definitions (closed bars only; timeframes: H1 = trend, M15 = signal)
- **Swing point**: a bar whose high (low) is the unique highest (lowest) of the `window` bars on each side; it is only known `window` bars later (`tools.analysis.indicators.pivots`). H1 uses `h1_swing_window` 3, M15 uses `swing_window` 5.
- **Trend (H1)**: up if the last two confirmed H1 swing highs are rising and the last two confirmed swing lows are rising (HH + HL); down if both are falling (LH + LL); otherwise none (no trade). The state at each M15 decision is that of the last closed H1 bar.
- **Resistance line (long)**: the horizontal level of the most recent confirmed M15 swing high. **Support line (short)**: the most recent confirmed M15 swing low. The line must be at most `level_max_age_bars` (96, one day of M15) old at the break.
- **Break**: an M15 bar closes above the resistance line + `break_buffer_atr` (0.1) x ATR(14) while the previous bar closed at or below it (first close beyond the line). Mirror for shorts. Each line can fire once.
- **Trend filter**: longs only in an H1 up trend, shorts only in a down trend.

## Rules (decision at the close of the breaking bar)
- **Entry**: market at the next M15 open.
- **Stop**: beyond the most recent confirmed opposite M15 swing point (long: the latest confirmed swing low below the close; short: swing high above) by `sl_buffer_atr` (0.1) x ATR. No trade if no such point exists, or if the stop distance is outside [`min_stop_atr` 1.0, `max_stop_atr` 3.0] x ATR.
- **Target**: `rr` (2.0) x planned risk. No other exit; no trailing.
- **Session**: the breaking bar closes between 00:00 and 19:00 UTC; everything flat at 20:45 UTC; news rules as in `config/backtest.toml [intraday]`. Executability as for the other intraday strategies (counted and reported).
- One position at a time.

## Parameters (`params.toml`)
`h1_swing_window` 3, `swing_window` 5, `atr_period` 14, `level_max_age_bars` 96, `break_buffer_atr` 0.1, `sl_buffer_atr` 0.1, `min_stop_atr` 1.0, `max_stop_atr` 3.0, `rr` 2.0, session start 00:00 (the user's wish to trade all day; the Asian hours lost for earlier strategies, so the result is also reported split by entry hour, descriptively). Conventional values; not optimized.

## Pre-registered criteria (fixed before the run)
Standard criteria of `config/backtest.toml [criteria]` on the in-sample window of the 4.2-year M15 file: min 30 trades, PF >= 1.2, drawdown within `risk.toml`, >= 60% profitable slices, >= 60% positive parameter neighbours, random-baseline p <= 0.05, cost x2 PF >= 1.0, EURUSDm control reported, plus the side check (BUY and SELL each net positive). No relaxation, no rescue variant (retest entry, other session, other buffers). Holdout stays unopened unless every in-sample criterion passes.

## Expected failure modes
- False breaks: price closes beyond a minor M15 swing high and returns (the line is a one-day-old minor level, not a major resistance); the 2R target needs a win rate above ~36% after costs.
- Breakout strategies were tried before (`donchian_trend` on D1/H4, `orb_gold`); gross edge was about zero on gold.
- Cost per trade ~0.1-0.15R with stops of 1-3 ATR(M15) (about 3-9 USD).
- Entering at the next open after the break chases the move; a retest entry would be a different (new) trial.

## What would falsify it
Any criterion above failing, or random entries with the same stops, targets and windows doing as well.

## Selection note (data-snooping)
Trial 18 on the same gold history (17 variants tried, none passed). It is the user's discretionary style written as rules; discretionary judgement of "which levels matter" is not captured by the one-day-old minor swing point, so a failure does not prove the user's real method has no edge, only that this mechanical version has none.

## Result (in-sample, XAUUSDm M15, 2022-09-27 to 2025-09-15; news calendar and random baseline applied; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 220 / 30.9% (exits: stop 133, target 45, flat 42) |
| Net R / per trade | **-45.0R / -0.205R** |
| Gross R / avg cost | -27.3R / 0.081R |
| Profit factor / at 2x costs | 0.688 / 0.512 |
| Max drawdown | 37.28% (limit 10%) |
| Profitable time slices / positive parameter neighbours | 0% / 0% |
| Random baseline | **p = 0.9461** (random mean -0.075R, i.e. the strategy was worse than random entries) |
| EURUSDm control PF | 0.793 |
| Side check | BUY -9.1R (117), SELL -36.0R (103) |
| By entry hour (descriptive) | 00:00-07:00 103 trades -31.5R; 07:00-19:00 117 trades -13.5R |

- Failed every criterion except the trade count; retired, no variants. Signal funnel (before any result was read): 6017 first-close breaks, 4543 blocked by session/trend, 1121 by the stop range, 351 signals, 220 traded after executability and one-position-at-a-time.
- Gross R is negative (-27R): entering on the close beyond a one-day-old minor swing line has no edge on gold; only 20% of trades reached the 2R target.
- The user's follow-up (use supply/demand zones for the stop and target) is a different rule set and is registered separately as `swing_break_sd` (trial 19), not as a rescue of this one.
