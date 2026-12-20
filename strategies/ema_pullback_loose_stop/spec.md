# ema_pullback_loose_stop (and ema_pullback_loose_market, ema_pullback_loose_limit)

Status: **RETIRED (failed in-sample, 2026-12-20)**. Written and the pass/fail criteria fixed on 2026-12-20 **before** this version was run. Holdout never opened. See "Result" below.
Parent: `ema_pullback_stop` v2 (see `../ema_pullback_stop/spec.md` for the full rules, hypothesis and the revision log).

## Why this exists
v2 left only ~40 setups in 25 months (222 candidate bars -> ~40 after the "2R room" check). With 11-20 in-sample trades the standard error is ~0.3R, so nothing could be concluded. To test the idea at all, the number of trades must reach at least the minimum (30) in-sample.

## The only two changes from v2
1. **RSI condition**: RSI(14) above 50 for buys / below 50 for sells (a state), instead of crossing 50 on the signal bar.
2. **No "2R room" check**: setups are no longer skipped because a major level is closer than 2R. The target stays a fixed 2R, so a trade can run into a level.

Everything else is identical: H1 regime, pullback to the EMA zone, Engulfing/Pin Bar, session 07:00-19:00 UTC, structure stop, 2R target, flat at 20:45 UTC, news rules, executability caps, risk 1% of equity.

## Pre-registered criteria (fixed before the run)
- The standard criteria in `config/backtest.toml [criteria]` (>= 30 trades, PF >= 1.2, drawdown inside the risk limit, >= 60% profitable periods, PF >= 1.0 at 2x costs, >= 60% of parameter variants positive, holdout PF >= 1.0).
- **Side check**: BUY and SELL must each have positive total R in-sample. If only buys earn, the strategy is "long gold during an uptrend", not a pullback edge.
- **Entry-order comparison** (stop / market / limit) is only read if each variant has >= 30 trades. Differences in expectancy below 0.1R are ties; a tie goes to `stop` (the user's rule). Otherwise prefer the more robust variant (cost-stress PF, share of profitable periods), not the highest PF.
- **No further relaxation.** This is the last loosening of this setup. If it fails the criteria, the setup is retired. A further version C that removes more conditions is not allowed; a new idea needs a new hypothesis and spec.
- Holdout stays unopened until one variant is frozen and has passed in-sample.

## Result (in-sample, XAUUSDm M15, 2024-11 to 2026-03; holdout untouched)
| Variant | Trades | Win rate | PF | Gross R | Net R | PF at 2x costs | Max DD | BUY R | SELL R | EURUSDm PF |
|---|---|---|---|---|---|---|---|---|---|---|
| stop | 175 | 32.6% | 0.92 | +2.1 | -8.3 | 0.79 | 13.7% | +2.1 | -10.4 | 0.92 |
| market | 248 | 33.9% | 0.91 | +2.4 | -13.6 | 0.76 | 21.0% | +3.5 | -17.1 | 0.93 |
| limit | 233 | 34.8% | 0.99 | +12.6 | -1.5 | 0.81 | 18.6% | +1.7 | -3.2 | 0.91 |

- **All three fail the criteria** (PF < 1.2; drawdown above the 10% risk limit; PF < 1 at 2x costs; parameter neighbours almost never positive; no news calendar) and **all three fail the side check** (SELL total R is negative in every variant).
- The sample is now large enough to read: win rate is ~33-35%, which is the break-even rate for a 2R target (1 / 3 = 33.3%). Gross R is about zero. This is what random entries with these stops and targets would produce: **no detectable edge** from the setup, and the entry order does not create one. The limit variant has the best gross result (+12.6R over 233 trades = +0.05R per trade) but its costs (~0.06R per trade) cancel it.
- **Executability**: 804-919 setups in-sample were skipped because the stop was wider than a minimum lot allows at 1,000 USD and 1% risk (max stop 9.84 USD), against 175-248 taken. About 80% of setups cannot be traded at this capital, and the ones that can are biased toward quiet, tight-stop moments.
- Per the pre-registered rule this setup is **retired**. No version C.
- **Random baseline (added later, news calendar applied, 500 runs)**: stop -0.087R vs random -0.087R (p = 0.48); market -0.070R vs -0.096R (p = 0.36); limit -0.015R vs -0.116R (p = 0.13). The setup is not distinguishable from random entries with the same stops, targets and costs. Random entries lose 0.09-0.12R per trade here (costs), so the limit variant's -0.015R is better than random but still negative and not significant.

## Expected failure modes
- Without the room check, a 2R target often sits behind a nearby level: lower hit rate than v2 implies.
- "RSI above 50" is almost always true during an H1 uptrend, so it adds little; the setup is effectively H1 regime + EMA pullback + reversal candle.
- More trades also means more exposure to the same market regime (a strong 2-year gold uptrend): a pass would not prove it works in a range or a downtrend.

## Selection note (data-snooping)
Setups tried on this gold history: `donchian_trend`, `bollinger_range`, `ema_pullback` (v2), and this loose version = 4 setups; with entry-order variants, 8 strategy variants in total. Read any pass accordingly.

## Known simplifications
Same as v2 (bar-based fills, fixed 2R target, stop before target within a bar). The execution bot does not yet support stop/limit orders, take-profit, session close or news flat.
