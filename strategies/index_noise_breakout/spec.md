# index_noise_breakout (trial 60)
Status: **NOT SUPPORTED** in-sample (2,529 trades, win 34.1%, PF 0.84, 7 of 10 criteria failed); no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 3).
**Hypothesis**: published intraday momentum pattern: when the index leaves the range that is usual for that time of day, large investors are still executing and the move continues to the close.
**Rules** (New York time, checks every 30 minutes, entries 10:00 to 15:00): noise = average of |price / 09:30 open - 1| at that time over the last 14 sessions. Upper band = max(open, previous close) x (1 + noise), lower band = min(open, previous close) x (1 - noise). Close above the upper band -> buy, below the lower band -> sell. Exit at a check back inside the band, or at 15:45. Stop 1 x ATR(14 days).
**Fails when**: range days; the CFD spread (2-4 bp) is far higher than the futures cost of the published tests.
