# index_ibs (trial 53)
Status: **NOT SUPPORTED** in-sample (trial 53, 426 trades, win 66.0%, PF 1.24, 2 of 10 criteria failed); no bot. Trial 57 ran it once on USTEC alone, 2024-2026: 80 trades, win 68.8%, PF 1.33, random p 0.164, **NOT SUPPORTED**. Method and criteria: `backtests/winrate_lab/spec.md` (round 2).
**Hypothesis**: same cause as `index_dip` (forced selling in a rising index is bought back), read from where the day closed in its range. The published internal-bar-strength pattern signals more often than RSI(2).
**Rules** (days end 17:00 New York): the last closed day is above its 200-day average and IBS = (close - low) / (high - low) < 0.2 -> buy at 19:00 New York. Exit at 19:00 after a day with IBS > 0.8, or after 230 H1 bars. Stop 3 x ATR(14 days). Long only.
**Fails when**: a dip becomes a crash. Strongly correlated with `index_dip`: not independent evidence.
**Simplifications**: 24-hour CFD days instead of cash sessions; no dividends.
