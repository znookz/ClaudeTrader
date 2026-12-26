# cross_daily_revert (trial 50)
Status: **NOT SUPPORTED** in-sample (trial 50, 1,739 trades, win 61.4%, PF 0.92); holdout not opened; no bot. Method and criteria: `backtests/winrate_lab/spec.md`.
**Hypothesis**: crosses of closely linked economies (AUD/NZD/CAD, EUR/GBP/CHF) have no lasting drift, so a stretched 2-day move tends to be partly undone.
**Rules**: as `index_dip`, but no trend filter and both sides: RSI(2) < 10 buy, RSI(2) > 90 sell; exit after a day closes above (buy) or below (sell) the 5-day average.
**Fails when**: policy divergence or a shock starts a trend (SNB, Brexit).
**Simplifications**: broker swap is a snapshot; several crosses share a currency, so trades are correlated.
