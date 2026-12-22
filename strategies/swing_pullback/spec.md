# swing_pullback - H4 + H1 trend, buy the pullback to the M15 swing low (trial 20)

Status: **FAILED in-sample (2026-12-22); running on demo by user decision for data collection only.** Spec, params and code committed (`1fcdfd7`) before the run; holdout never opened. Definitions are Claude's translation of the user's request; not tuned afterwards.

## The user's description
"Read the trend from H4 and H1 together, trade mainly on M15. If the trend is up, play toward the swing low: a Buy there is more likely to work."

## Definitions (closed bars only)
- **Swing point**: unique highest/lowest bar of `window` bars on each side (`tools.analysis.indicators.pivots`), known `window` bars later. Windows: M15 `swing_window` 5, H1 `h1_swing_window` 3, H4 `h4_swing_window` 3.
- **Trend per timeframe**: up = last two confirmed swing highs rising and last two swing lows rising; down = both falling; else none.
- **H4** bars are built from the H1 history (4 consecutive H1 bars starting at 00/04/08/12/16/20 UTC; an H4 bar with fewer than 4 H1 bars is dropped); an H4 bar is usable from its close. H1 and H4 states are aligned to each M15 decision with `attach_closed_bars` (no look-ahead).
- **Combined trend**: long only if H4 and H1 are both up; short only if both are down; otherwise no trade.

## Rules (decision at the close of an M15 bar)
- **Long setup** (combined trend up): the most recent confirmed M15 swing low `L` (at most `level_max_age_bars` 96 bars old, not used before) with the close above it by between `min_pullback_atr` (0.5) and `max_pullback_atr` (3.0) x ATR(14): place a **limit buy at L**, valid for `limit_expiry_bars` (8) bars (price pulls back to the swing low). Short: mirrored (limit sell at the most recent swing high, close below it by the same range, combined trend down).
- **Stop**: long `L - sl_buffer_atr (1.0) x ATR` (so the stop distance from the limit is 1.0 x ATR(14) at the decision bar, about 3-6 USD); short `H + 1.0 x ATR`. Fixed buffer, no separate stop-range filter.
- **Target**: the most recent confirmed M15 swing high above the entry (long; swing low below for short) if its distance is within [`min_rr` 1.0, `max_rr` 3.0] x risk; farther than `max_rr` -> `max_rr` x risk; closer than `min_rr` or none -> `fallback_rr` (2.0) x risk.
- **Session**: the decision bar closes between 00:00 and 19:00 UTC (user wants all-day trading); flat 20:45 UTC; news rules as in `config/backtest.toml [intraday]`. One position or pending order at a time; each swing level is used once. Limit fills need 0.5 x spread penetration (engine rule).

## Parameters (`params.toml`)
`swing_window` 5, `h1_swing_window` 3, `h4_swing_window` 3, `atr_period` 14, `level_max_age_bars` 96, `min_pullback_atr` 0.5, `max_pullback_atr` 3.0, `limit_expiry_bars` 8, `sl_buffer_atr` 1.0, `min_rr` 1.0, `max_rr` 3.0, `fallback_rr` 2.0. Conventional values; not optimized. The result is also reported split by entry hour and side, descriptively.

## Pre-registered criteria (fixed before the run)
Standard criteria of `config/backtest.toml [criteria]` on the same 4.2-year M15 in-sample window: min 30 trades, PF >= 1.2, drawdown within `risk.toml`, >= 60% profitable slices, >= 60% positive parameter neighbours, random-baseline p <= 0.05, cost x2 PF >= 1.0, EURUSDm control reported, plus the side check (BUY and SELL each net positive). No relaxation, no rescue variant. Holdout stays unopened unless every in-sample criterion passes.

## Expected failure modes
- Buying a swing low in an uptrend is the same idea as `smc_fvg` / `ema_pullback_*` (buy the dip with the trend), which had no edge on gold; swing lows are the most obvious level, and stop runs through them are common (the stop sits 1 ATR beyond to leave room).
- A limit at the exact swing low often fills only on a sweep of it, so fills may be followed by continuation down.
- Both H4 and H1 up is a rare, late-trend state; few trades.

## What would falsify it
Any criterion above failing, or random limit entries with the same stops, targets and windows doing as well.

## Selection note (data-snooping)
Trial 20 on the same gold history (19 variants tried, none passed); a direct follow-up to the user's idea, not an independent hypothesis.

## Result (in-sample, XAUUSDm M15, 2022-09-27 to 2025-09-15; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 283 / 26.9% (exits: stop 198, target 58, flat 27) |
| Net R / per trade | **-49.1R / -0.174R** |
| Gross R / avg cost | -5.7R / 0.153R |
| Profit factor / at 2x costs | 0.774 / 0.511 |
| Max drawdown | 46.04% (limit 10%) |
| Profitable time slices / positive parameter neighbours | 20% / 0% |
| Random baseline | **p = 0.4291** (random limit entries with the same stops/targets: -0.192R per trade) |
| EURUSDm control PF | 0.704 |
| Side check | BUY -13.3R (160), SELL -35.8R (123) |
| By entry hour (descriptive) | 00:00-07:00 103 trades -10.3R; 07:00-19:00 180 trades -38.8R |

- Failed 6 criteria; retired, no variants. Signal funnel (before any result was read): 150,659 swing-level candidates, 146,910 blocked by session/H4+H1 trend (the combined trend is rare), 2,458 outside the pullback range, 1,291 signals, 283 traded (limit not filled or position busy for the rest).
- BUY, the side the user expected to be better in an uptrend, lost -13.3R on 160 trades (gross is about zero: -5.7R in total, cost 0.15R per trade eats it). SELL lost -35.8R. Result equals random limit entries with the same exits (p = 0.43).
- Running it on demo is the user's decision (their style: trend on H4+H1, buy at the swing low). Expected about -0.17R per trade, about 0.27 trades per day.
