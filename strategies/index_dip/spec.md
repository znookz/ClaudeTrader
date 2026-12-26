# index_dip (trial 49)
Status: **NOT SUPPORTED** in-sample (trial 49, 213 trades, win 66.2%, PF 1.15); holdout not opened; no bot. Method and criteria: `backtests/winrate_lab/spec.md`.
**Hypothesis**: short sell-offs in rising equity indices are partly forced selling and hedging and are bought back within days (the published Connors RSI-2 pattern). Known counter-force: broker financing on long index CFDs is about 2.4 bp per day.
**Rules** (days end 17:00 New York, built from H1): if the last closed day is above its 200-day average and RSI(2) < 10 -> buy at 19:00 New York. Exit at 19:00 after a day closes above the 5-day average, or after 230 H1 bars (about 10 days). Stop 3 x ATR(14 days). Long only.
**Parameters**: 7 numeric, taken from the published rule, not tuned.
**Fails when**: a dip becomes a crash; indices fall together, so eight symbols are far fewer than eight independent tests.
**Simplifications**: CFD prices without dividends; broker swap is a snapshot (conservative case 10% per year).
