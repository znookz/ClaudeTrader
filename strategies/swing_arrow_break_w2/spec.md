# swing_arrow_break_w2 - break of the latest swing arrow (trial 33)

Pre-registered before the first run (2026-12-24). Requested by the user: trade the break of the latest CT_Swing arrow.
Two windows are fixed in advance: w2 (the value on the user's chart, trial 33) and w5 (project default, trial 34). No others.

## Rules (M15, XAUUSDm; EURUSDm control)
- Level: the latest confirmed swing high / low (only highest / lowest bar among 2 bars each side; known 2 closed bars later).
- Buy: M15 closes above the latest swing high. Sell: closes below the latest swing low. Enter at the next open. One trade per level; level at most 96 bars old.
- Stop: the latest opposite swing, 0.1 x ATR beyond. Trade skipped unless the stop distance is 1-3 x ATR. Target 2R.
- No trend filter. Entries 07:00-19:00 UTC, flat 20:45, news blackout, one position at a time, spread / slippage / swap modeled.

## Falsification
`config/backtest.toml [criteria]` on in-sample. The holdout is not opened unless in-sample passes.
Prior evidence against: swing_break (trial 18) and two other breakout families failed. 32 variants tried before these.

## Result (2026-12-24, in-sample; holdout not opened)
**FAIL.** 1372 trades, win 37.0%, PF 0.83, net -126.7R (-0.092R per trade), gross -24.7R, max drawdown 74.73%. Random-entry p and other failed criteria: see the report in `backtests/swing_arrow_break_w2/`.
