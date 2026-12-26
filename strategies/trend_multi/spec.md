# trend_multi (trial 59)
Status: **NOT SUPPORTED** in-sample (265 trades, win 30.2%, PF 0.36, 8 of 10 criteria failed); no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 3).
**Hypothesis**: 12-month time-series momentum is the best documented trend effect in futures; spreading it over 28 markets smooths the months.
**Rules** (days end 17:00 New York): on the first trading day of each month compare the last close with the close 252 days earlier. Higher -> long, lower -> short, held until the direction changes at a month start. Entries only on the first two days of a month (the second day is used when a position had to be reversed). Stop 10 x ATR(20 days) as a safety net.
**Fails when**: sharp reversals; financing of long holding times. Currency crosses may simply not trend.
**Simplifications**: position size is fixed at entry; swap is today's value scaled to price.
