# structure_break_open - structure breaks into open space (trial 25)

Status: **INCONCLUSIVE on the holdout (2026-12-22); runs on demo since 2026-12-22 (user decision, data collection).** Spec, rules and code committed (`7a3e687`) before the one-time run; the holdout is now used up.

## Origin (data-snooping)
Found after the run of trial 24: of 1,136 in-sample trades, the 146 without a swing level ahead made +42.5R (+0.29R per trade, t 1.8); five trades made 36R of it and the median trade lost 1R. The in-sample window produced the idea, so its numbers are not evidence. The test is the holdout window only (2025-09-15 to 2026-12-21), which has never been run for any structure_break rule. The user approved opening it on 2026-12-22, overriding the usual order (in-sample pass first). Other, unrelated screens (hour-of-day, post-news drift) have covered that period.

## Hypothesis
When M15 structure breaks and there is no recent swing level in the way, nobody is waiting to take the other side, so a few moves run for hours and pay for many small losses.

## Rules
Entry, stop, session and news rules identical to [structure_break](../structure_break/spec.md). Extra condition: no confirmed M15 swing low (sell) / swing high (buy), window 5, of the last 192 bars lies 1.0 x risk or more beyond the signal close (0.1 x ATR buffer included, same code as trial 24). A level closer than 1R does not count as one. No target; exit at the stop or at 20:45 UTC.

## Parameters
Exactly those of trial 24 (`target_swing_window` 5, `target_lookback_bars` 192, `target_buffer_atr` 0.1, `min_rr` 1.0, `swing_window` 3, `atr_period` 14, `sl_buffer_atr` 0.1). Nothing is tuned.

## Pre-registered decision (holdout, net of costs, `backtests/screens/open_space_holdout.py`)
- **DROP**: mean net R <= 0. The idea is closed, no variants.
- **SUPPORTED**: mean > 0 and PF >= 1.2 and p <= 0.05 against 2,000 random-entry runs (same count, side mix, stops and exits) and mean still > 0 without the single best trade.
- **INCONCLUSIVE**: anything else. No claim of edge; only new data (demo) can add evidence.

Side split and drawdown are descriptive. Expected about 60 trades with a standard deviation near 2R, so the standard error is about 0.25R: an effect of +0.29R would reach p <= 0.05 only about a third of the time. INCONCLUSIVE is a likely outcome even if the effect is real, and SUPPORTED would still be one pass after 25 trials.

The holdout is used up for this rule after this run.

## Result (holdout, XAUUSDm M15, 2025-09-15 to 2026-12-21)
| Item | Holdout (the test) | In-sample (produced the idea, not evidence) |
|---|---|---|
| Trades / win rate | 47 / 36.2% (stop 26, flat 21) | 152 / 41.4% |
| Net R / per trade | **+3.6R / +0.076R** (standard error 0.249) | +42.1R / +0.277R |
| Profit factor | 1.13 (needs 1.2) | 1.50 |
| Random baseline p | **0.342** (needs 0.05) | 0.039 (50-run rehearsal) |
| Mean without the best trade | **-0.035R** (needs > 0) | +0.225R |
| Max drawdown | 9.4% | 8.2% |
| BUY / SELL | +3.3R (28) / +0.2R (19) | +25.3R (88) / +16.8R (64) |

- **INCONCLUSIVE** by the pre-registered rule: mean above zero, but PF, p and the best-trade check all fail. The effect shrank to about a quarter of the in-sample size, as expected for a subgroup picked after the fact. 47 trades cannot tell +0.076R from zero or from +0.3R.
- **`tools.backtest.run --holdout` reports `CRITERIA_MET`. Do not read that as a pass**: its in-sample half (PF 1.50, p 0.006, cost stress, neighbours) is judged on the data that suggested the rule, and its holdout half only asks for PF >= 1.0 and 10 trades. The decision rule above was fixed first and takes precedence. Because of this report the bot's backtest gate would let the strategy through; adding it to the bot remains the user's decision.
- EURUSDm control (in-sample) PF 0.89.
- About 3 trades per month. Only new data can add evidence; at this rate that takes well over a year.
