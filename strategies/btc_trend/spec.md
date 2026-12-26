# btc_trend (trial 58)
Status: **NOT SUPPORTED** in-sample (54 trades, win 40.7%, PF 3.57, 1 of 10 criteria failed); no bot. Trial 64 (same rule on ETHUSD): 55 trades, PF 2.02, also **NOT SUPPORTED**. Method and criteria: `backtests/winrate_lab/spec.md` (round 3).
**Hypothesis**: crypto prices trend for weeks because new buyers and forced liquidations follow the price; the size of the moves dwarfs the cost.
**Rules** (days end 17:00 New York, 7 days a week): last closed day closes above the highest high of the 20 days before it -> buy at 19:00 New York; below the lowest low -> sell. Exit at 19:00 after a close beyond the 10-day low (long) or 10-day high (short). Stop 3 x ATR(20 days). One position.
**Fails when**: long sideways ranges; many small losses between few large wins.
**Simplifications**: today's swap scaled to the median price of the period, although the price moved from 3,000 to 69,000.
