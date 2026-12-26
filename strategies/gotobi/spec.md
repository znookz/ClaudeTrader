# gotobi (trial 66)
Status: **NOT SUPPORTED** in-sample (399 trades, win 55.6%, PF 1.06, 4 of 9 criteria failed); no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 4).
**Hypothesis**: Japanese companies settle bills on the 5th, 10th, 15th, 20th, 25th and 30th and buy dollars at the 9:55 Tokyo fixing; the price rises into it (Bessho, Sugimoto, Suzuki 2023).
**Rules** (Tokyo time): on such days buy USDJPY at 03:00, sell at 10:00. Tuesday to Friday; a weekend date moves to the Friday before. Stop 1 x ATR(14 days).
**Fails when**: others buy earlier and the move is gone; the yen trends the other way.
**Simplifications**: Japanese holidays unknown; the exit is 5 minutes after the fixing; the published test covers 2018-2020, which is inside our period.
