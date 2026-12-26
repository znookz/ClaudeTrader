# weekend_gap (trial 52)
Status: **NOT SUPPORTED** in-sample (trial 52, 865 trades, PF 0.57); holdout not opened; no bot. Method and criteria: `backtests/winrate_lab/spec.md`.
**Hypothesis**: Sunday opening prices are set in a thin market and overshoot; liquidity on Monday pulls the price back to the Friday close.
**Rules** (M15): at 19:00 New York on Sunday (two hours after the open, when spreads are normal) compare the close with the last close of Friday. If the gap is at least 0.25 x ATR(14 days), trade toward the Friday close. Target: the size of the remaining gap. Stop 1 x ATR. Exit Monday 16:00 New York.
**Fails when**: the gap carries real news (elections, war) and continues.
**Simplifications**: part of the gap may already be closed at 19:00; the pairs share currencies, so one weekend is close to one observation.
