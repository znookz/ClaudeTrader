# structure_break_sr - structure_break with a chart-based target (trial 24)

Status: **pre-registered, not run yet**.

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
