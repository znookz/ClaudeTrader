# gold_night_revert (trial 55)
Status: **NOT SUPPORTED** in-sample (trial 55, 2,235 trades, PF 0.63); holdout not opened; no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 2).
**Hypothesis**: `night_revert` made money before costs on the crosses (+0.036R per trade, 13,106 trades) and lost it to a cost of 0.25R. Gold has the same quiet hours and a far smaller spread relative to its range, so the same effect could survive there.
**Rules**: identical to `night_revert`, applied to XAUUSD. Silver is a control and does not count.
**Fails when**: gold trends in Asian hours (Chinese demand); three earlier strategies lost money in these hours.
