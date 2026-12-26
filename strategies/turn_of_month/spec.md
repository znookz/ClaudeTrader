# turn_of_month (trial 63)
Status: **NOT SUPPORTED** in-sample (262 trades, win 51.9%, PF 1.14, 3 of 10 criteria failed); no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 3).
**Hypothesis**: salaries and pension money are invested around the month end, which lifts indices for a few days.
**Rules** (days end 17:00 New York; weekdays, holidays ignored): buy at 19:00 New York when the last weekday of the month begins, sell at 19:00 when the fourth weekday of the new month begins. Long only. Stop 3 x ATR(14 days).
**Fails when**: financing and spread eat a small average gain; one trade per index and month, all at the same time.
