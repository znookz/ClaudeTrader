# index_gap_fade (trial 54)
Status: **NOT SUPPORTED** in-sample (trial 54, 2,221 trades, PF 0.64); holdout not opened; no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 2).
**Hypothesis**: small opening gaps of the cash market without major news are mostly overnight noise, and cash-session liquidity closes them. In and out the same day, so no financing cost, which was the largest cost of `index_dip`.
**Rules** (M15): at the cash open compare the price with the last cash-session close. Gap between 0.2 and 0.6 x ATR(14 days) -> trade toward that close. Target: the previous close. Stop 0.5 x ATR. Flat at the cash close.
**Fails when**: the gap is the start of a trend day; spread is large against a small gap.
**Simplifications**: Tokyo close is fixed at 15:00 (15:30 since November 2024).
