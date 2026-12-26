# london_break (trial 61)
Status: **NOT SUPPORTED** in-sample (9,362 trades, win 39.8%, PF 0.80, 8 of 10 criteria failed); no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 3).
**Hypothesis**: the popular London breakout: the quiet Asian range is left when European orders arrive, and the first break continues.
**Rules** (New York time): range = high and low from 19:00 to 03:00. First M15 close outside it between 03:00 and 06:00 -> trade in that direction. Stop = height of the range. No target; exit at 11:30. One trade per day and pair.
**Fails when**: false breaks; everybody knows the pattern.
