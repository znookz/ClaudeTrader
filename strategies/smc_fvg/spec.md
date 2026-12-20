# smc_fvg - Fair Value Gap retest (Smart Money Concepts, operationalized)

Status: **RETIRED (failed in-sample, 2026-12-20)**. Written and the pass/fail criteria fixed on 2026-12-20 **before** it was run. Holdout never opened. See "Result".

**Read this first.** "Fair value gap" is usually drawn by eye. This spec turns it into numbers chosen by Claude; a result describes *these definitions*, not SMC in general. Definitions are not tuned afterwards.

## Hypothesis
A strong impulse candle that leaves a three-candle gap (no overlap between candle 1 and candle 3) shows one-sided order flow. Price often returns to fill part of the gap before the move continues. Trading the retest in the direction of the H1 trend gives a close, structure-based stop.

## Definitions (closed bars only; candles are the last three closed M15 bars: 1 = two bars ago, 2 = impulse, 3 = latest)
- **Bullish FVG**: low of candle 3 > high of candle 1. The gap is [high 1, low 3]. Impulse candle 2 must be bullish with a body >= `impulse_body_atr` (1.0) x ATR(14). The gap must be >= `min_gap_atr` (0.3) x ATR. **Bearish FVG** is the mirror (high 3 < low 1, bearish impulse).
- **HTF bias** (`htf_bias`): bullish FVG only when the last closed H1 bar is in an up regime (close > EMA50, EMA20 > EMA50, EMA20 rising over 3 bars); bearish mirrored. Otherwise no trade.
- **Session**: candle 3 closes between 07:00 and 19:00 UTC; everything flat at 20:45 UTC; news rules as in `config/backtest.toml [intraday]`.

## Rules (decision at the close of candle 3)
- **Entry**: limit at `entry_fraction` (0.5) into the gap from its far side (buy: gap top - 0.5 x gap; sell: gap bottom + 0.5 x gap), valid `expiry_bars` (16) bars. A limit must be traded through by 0.5 x spread to fill.
- **Stop**: beyond the impulse candle's far extreme (buy: low of candle 2; sell: high of candle 2) by `sl_buffer_atr` (0.1) x ATR. Skipped if on the wrong side.
- **Target**: `rr` (2.0) x planned risk from the limit price.
- **Executability** as in risk-manager (stop <= 9.84 USD for the minimum lot at 1,000 USD / 1%; >= 5 x spread). Counted and reported.

## Parameters (`params.toml`)
`min_gap_atr` 0.3, `impulse_body_atr` 1.0, `entry_fraction` 0.5, `sl_buffer_atr` 0.1, `rr` 2.0, `expiry_bars` 16, `atr_period` 14, plus the H1 regime settings. Conventional values; not optimized.

## Pre-registered criteria (fixed before the run)
Same as `smc_choch_ob`: standard criteria, random-baseline p <= 0.05, side check (long and short each positive), no relaxation and no variant. If it fails it is retired; a version without the HTF filter, with different gap sizes, or with market entry is a new trial. Holdout stays unopened until the in-sample criteria pass.

## Result (in-sample, XAUUSDm M15, 2024-11 to 2026-03; news calendar and random baseline applied; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 198 / 37.4% |
| Gross R / net R | +18.0R / **+4.1R** (+0.02R per trade; average cost 0.07R) |
| Profit factor / PF at 2x costs | 1.03 / 0.82 |
| Max drawdown | 18.4% (limit 10%) |
| Profitable time slices | 2 of 5 (the 5 slices: -5.7R, -0.6R, +7.2R, +19.8R, -16.6R) |
| Parameter variants positive | 8 of 14 (57%, needs 60%) |
| Random baseline | strategy +0.021R vs random -0.133R (std 0.09), **p = 0.044**, z = 1.69 |
| EURUSDm control | PF 0.68 |
| Side check | BUY **+18.6R** (137 trades), SELL **-14.5R** (61 trades): sell side negative, **fails** |

- **Failed**: PF 1.03 < 1.2, drawdown, profitable slices, cost stress, parameter neighbours (just under) and the side check. Per the pre-registered rule it is retired; no variant.
- It is the only one of the 11 variants that beats the random baseline at the 5% level, and only just (p = 0.044). With 11 variants tried on the same data, about 0.5 p-values below 0.05 are expected by chance alone, so this is weak evidence; together with the failed side check (all the profit is on the long side during a 2-year uptrend) it does not support a claim of edge.
- **No rescue**: "long-only FVG" or "FVG without the H1 filter" would be post-hoc variants chosen after seeing this table, i.e. new trials with new specs and a stricter reading (12th variant).

## Expected failure modes
- Most gaps are filled and then continue through (the stop is hit): a 2R target needs a win rate above ~36%.
- Adverse selection on limit fills; large impulse candles often occur at news (blocked by the news rules, so the strategy is biased to quieter periods).
- A stop beyond the impulse candle can be wider than the minimum lot allows (skipped), selecting small impulses.
- ~2 years of M15 data, mostly an uptrend.

## What would falsify it
The criteria above, and baseline p > 0.05 meaning random entries with the same stops, targets and windows do as well.

## Selection note (data-snooping)
7 setups and 11 variants have been tried on this gold history including this one (see `smc_choch_ob`). All earlier ones failed.

## Known simplifications
Bar-based fills (stop before target inside a bar); no partial gap-fill tracking (a gap already filled before the limit is placed is not detected).
