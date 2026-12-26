# gold_night (trial 62)
Status: **NOT SUPPORTED** in-sample (1,705 trades, win 46.1%, PF 0.83, 8 of 10 criteria failed); no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 3).
**Hypothesis**: gold has been reported to rise during Asian hours (physical buying) and to be weak around the London fixings.
**Rules** (New York time): buy every night at 19:00, sell at 03:00. Stop 1 x ATR(14 days). No filter.
**Fails when**: the drift is smaller than the spread; it is only the general rise of gold (the baseline buys at other hours).
