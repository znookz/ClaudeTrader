trigger: judging or re-running the handbook_bot variants (trials 27-29)

# Variants of handbook_bot

Status: **both NOT SUPPORTED (2026-12-22).** Pre-registered in commit `9ddf5ce`, before any profit or loss of these variants was seen; results at the end. User request: change the target rule into a new strategy, and trade every day by looking for gaps in the chart. Definitions in `config/handbook_variants.toml`; backtest only. The demo bot runs `multi` since 2026-12-22 (last section).

## Trial 27 - `tp15`
Entries and stops of the book (setups 1-5) unchanged. Target = entry + 1.5 x (entry - stop), from the bid/ask at order time. The book's setup target, the "target must be a confirmed swing" rule and the H1 obstacle rule (G3) are not used. 1.5 is the book's own minimum RR, not a tuned value. The retest cancel "price reached the target before the rejection bar" keeps the book's level + range height.

## Trial 28 - `fvg_daily`
Setup 6 only; the book's V5-V6 steps applied to every M15 fair value gap (D6), both sides, no trend filter:
1. Track the latest gap per side; usable from the bar after its third bar, once.
2. First bar that trades back into the gap starts the plan.
3. Within 12 bars: a bar that touches the gap, closes beyond the previous bar's extreme and passes D7 -> market order. A close beyond the far edge cancels.
4. Stop = extreme since the first touch bar, buffer 1.00 USD (plus spread for sells). Target 1.5 x risk.

The direction filter was chosen **by counting orders only** (share of 1,101 weekdays with at least one order): H4+H1 trend 13%, H4 trend 40%, last H4 break 61%, no filter 85%. The user wants daily trades, so no filter. A rule with real conditions cannot guarantee an order every single day.

## Common
G8 filters, day rules (3 orders, 2 losses in a row, 2% loss), 1% risk, forced close 20:45 UTC, costs as in trial 26. Primary run for each: XAUUSDm M15, 10,000 USD, 2022-09-28 to 2026-12-22. This period has been used by 26 earlier trials; closely related ideas (`smc_fvg`, `smc_fvg_allday`) lost money on it, so a loss is the expected outcome of trial 28.

## Pre-registered decision (net R per trade, each trial separately)
- **NOT SUPPORTED**: mean <= 0.
- **SUPPORTED (demo only)**: at least 100 trades; mean - 1.96 x SE > 0; PF >= 1.2; mean > 0 both before and from 2025-09-15; and better than 95% of 200 random-entry runs with the same stops, targets and costs.
- **INCONCLUSIVE**: anything else.

Secondary, no decision: 1,000 USD; zero cost. No follow-up parameter changes on this data; any further change is a new trial.

## Result (2026-12-22)
| | tp15 (trial 27) | fvg_daily (trial 28) |
|---|---|---|
| Orders / weekdays with an order | 68 / 6% | 1,495 / 85% |
| Win rate (1.5R target needs 40% before cost if every trade ends at stop or target) | 36.8% | 38.3% |
| Net R, mean +- SE | -5.5R, -0.081 +- 0.124 | **-140.3R, -0.094 +- 0.029** |
| Money from 10,000 USD | -551 | **-7,452** (max drawdown 77%) |
| PF | 0.84 | 0.84 |
| Before / from 2025-09-15 | -0.198 / +0.244 (18 trades) | -0.092 / -0.099 |
| Zero cost | -1.2R | -46.3R |
| 1,000 USD | -2.2R (37 orders) | -115.2R (731 orders) |

- Both **NOT SUPPORTED** (mean <= 0). No random baseline was run: it is only needed for a SUPPORTED reading.
- `fvg_daily` is a clear negative (about 3 standard errors below zero, both periods, both sides) and loses even at zero cost: the entry has no edge, and trading daily only makes the loss arrive faster.
- `tp15` fixes the frequency only from 3 to 68 orders and its result cannot be told from zero.

---

# Trial 29 - `swing_choch` (pre-registered 2026-12-22, before its result was seen)

Origin: the user marked one bar in a chart (M15, 2026-12-22 21:00 Thai time) and asked for a buy when a bar closes above the swing high that follows a swing low. The rule is read from that picture; the real bars of the picture are a unit test. That single winning example is not evidence.

Rules (buy side; sell is the mirror image):
1. Swings on M15 with one bar on each side. The book's two bars do not recognise the user's high (a later bar was 0.01 higher).
2. The latest confirmed swing high lies after the latest confirmed swing low.
3. First bar that closes above that high and passes D7 (bullish, body >= 50% of the range) -> market order at the next open. If the first close fails D7 there is no entry for that high.
4. Stop = lowest low from the swing low to the entry bar, minus 1.00 USD (plus spread for sells). Target 1.5 x risk. No trend filter: the marked trade was against H4 and H1.

Everything else (filters, day rules, 1% risk, 20:45 UTC close, costs, period, decision rule including the random baseline for SUPPORTED) as in "Common" and "Pre-registered decision" above. Primary: 10,000 USD, both sides together. The buy side alone is descriptive. Related failures on the same data: `swing_break` (-45R), `structure_break` (-155R).

## Result (2026-12-22): NOT SUPPORTED
Pre-registered in commit `b3ced0c`. Mean <= 0, so the random baseline was not run.

| | swing_choch (trial 29) |
|---|---|
| Orders / weekdays with an order | 1,481 / 87% (1.3 per weekday) |
| Win rate | 42.7% (stop 602, target 396, 20:45 close 483) |
| Net R, mean +- SE | **-10.3R, -0.007 +- 0.027**, PF 0.99 |
| Money from 10,000 USD | -1,801 (max drawdown 42%) |
| Before / from 2025-09-15 | -0.017 +- 0.032 / +0.016 +- 0.051 (440 orders) |
| Zero cost | +34.5R, +0.023 +- 0.027 |
| 1,000 USD | -50.3R (610 orders, none after 2025-09: lot below minimum) |

- Near break-even, not a clear negative like `fvg_daily`; before cost it cannot be told from zero either.
- Descriptive only: buys +28.4R, sells -38.7R; entries 00:00-04:00 UTC +55R. Both were seen after the run; using either is a new trial that needs unseen data.

---

# `multi` - demo bot since 2026-12-22 (no backtest, no trial number)

User decision: one bot, setups 1-7 together, each order uses the setup whose pattern the chart shows at that bar; no setup is dropped because of its single-setup result, and no further backtest. Setup 6 uses `gap_direction = "h4h1"` (trial 28 used `any`) so that it follows the trend and does not crowd out the others. Target 1.5R, risk 0.25%, own magic (20261213), comment `HBM:S<setup>`, own runtime folder.

There is no evidence of an edge: the setups failed alone and the combination is untested. Compare setups from the demo journal only with at least 30 orders per setup.
