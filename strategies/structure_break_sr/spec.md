# structure_break_sr - structure_break with a chart-based target (trial 24)

Status: **FAILED in-sample (2026-12-22); not running on demo.** Spec, params and code committed (`41519ed`) before the run; holdout never opened.

## Request
User, 2026-12-22, after `structure_break` (trial 23) failed: "TP 1:1 may be too short ... set the TP from the chart, do not fix it."

## This is a rescue variant
Trial 23's spec said "no rescue variant"; the user overrides that. The entry already failed with gross -32R and no better than random entries, and its neighbours rr 0.75 and 1.25 gave the same loss per trade (-0.127R, -0.134R). A target changes how the result is distributed, it cannot give an entry an edge it lacks. A farther target also means the stop is hit more often, not less. Expected result: FAIL. A marginal pass would need new data before it means anything.

## Rules
Entry, stop, session and news rules identical to [structure_break](../structure_break/spec.md). Only the target differs:
- Sell: the nearest confirmed M15 swing low (`target_swing_window` 5) of the last `target_lookback_bars` 192 bars (2 days) that lies at least `min_rr` 1.0 x risk below the signal close; the target sits 0.1 x ATR(14) in front of it. Buy mirrored with swing highs.
- No upper cap. If there is no such level, no target: the trade ends at the stop or at 20:45 UTC.

## Parameters
As structure_break, without `rr`; plus `target_swing_window` 5, `target_lookback_bars` 192, `target_buffer_atr` 0.1, `min_rr` 1.0. Not optimized.

## Pre-registered criteria
Same as trial 23 (standard criteria, EURUSDm control reported, BUY and SELL each net positive). Net R per trade is also compared with trial 23 (-0.128R). Holdout stays closed unless all pass. No further target variants of this entry.

## Selection note
Trial 24 on the same gold history (23 variants tried, none passed).

## Result (in-sample, XAUUSDm M15, 2022-09-27 to 2025-09-15; holdout untouched)
| Item | structure_break_sr | structure_break (1:1) |
|---|---|---|
| Trades / win rate | 1,136 / 35.6% | 1,211 / 45.3% |
| Exits stop / target / flat | 656 / 275 / 205 | 593 / 501 / 117 |
| Net R / per trade | **-140.5R / -0.124R** | -155.5R / -0.128R |
| Gross R / avg cost | -16.6R / 0.109R | -32.3R / 0.102R |
| Profit factor / at 2x costs | 0.804 / 0.568 | 0.76 / 0.53 |
| Max drawdown | 79.0% | 80.0% |
| Random baseline p | 0.639 | 0.665 |
| Profitable slices / positive neighbours | 0% / 0% | 0% / 0% |
| EURUSDm control PF | 0.656 | 0.655 |
| BUY / SELL | -19.6R (546) / -120.9R (590) | -47.1R / -108.3R |

- Median target 1.5R (mean 2.0R, max 9.8R). As expected, a farther target made winners larger, wins rarer and stop-outs more frequent (58% vs 49%); the loss per trade did not change.
- **Post-hoc observation, not evidence**: the 146 trades with no level ahead (no target, held to the stop or 20:45) made +42.5R (+0.29R per trade, t 1.8, both sides and every year positive), but the five best trades made 36R of it and the median trade is -1.0R. It is a subgroup seen after the run; the in-sample window can no longer test it. It would need its own spec and data not used here.
