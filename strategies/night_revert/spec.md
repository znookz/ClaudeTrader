# night_revert (trial 48)
Status: **NOT SUPPORTED** in-sample (trial 48, 13,106 trades, PF 0.43); holdout not opened; no bot. Method and criteria: `backtests/winrate_lab/spec.md`.
**Hypothesis**: after the New York close no home market of these crosses is active; moves are order-flow noise supplied by dealers and tend to return to the average. Known counter-force: cost is large against a small target.
**Rules** (M15, New York time): bar closes between 19:00 and 01:00. Close below the lower Bollinger band (20, 2.0) -> buy at the next open; above the upper band -> sell. Skip if the average is closer than 3 spreads. Stop 3 x ATR(14, M15). Exit at the next open after a close back at or beyond the 20-bar average, or after 02:00.
**Parameters**: 5 numeric, conventional values, not tuned.
**Fails when**: a trend starts in Asia (BoJ/RBA/RBNZ, surprise news); spreads widen; the target is too small after cost.
**Simplifications**: only US events are in the calendar; stored spread is the bar minimum.
