# orb_gold - Opening Range Breakout on gold (London and New York opens)

Status: **RETIRED (failed in-sample, 2026-12-20)**. Written and the pass/fail criteria fixed on 2026-12-20 **before** it was run. Holdout never opened. See "Result".
Origin: idea adapted from the opening-range-breakout skill in github.com/jakeschincariol/day-trader-skill (US stocks; rules re-derived here, no code copied). That repo has no strategy-level evidence: its own example is a coin flip. This spec makes no profitability claim.

## Hypothesis
Gold liquidity and information arrive in bursts at the London open and around the US data / COMEX open. The first 30 minutes of each session define a range; a bar that *closes* outside it shows the market has chosen a direction for the next few hours, and the range midpoint is a natural, close stop. Unlike the earlier indicator setups this rests on a structural effect (time-of-day liquidity), and its stop is short enough to be tradable at 1,000 USD.

## Rules (decision at M15 bar close, fill at the next M15 open)
Two sessions, each in the **local time of its market** (so daylight saving is handled):
| Session | Time zone | Range window | Entries allowed (bar must close by) | Exit at |
|---|---|---|---|---|
| London | Europe/London | 08:00-08:30 | 11:00 | 12:30 |
| New York | America/New_York | 08:30-09:00 | 11:30 | 13:00 |

- **Range**: high and low of the first `or_bars` (2) M15 bars of the window. If a bar is missing, no trade that day for that session.
- **Trigger**: the first M15 bar after the window whose **close** is above the range high (long) or below the range low (short). A wick does not count. Only the first break of the day per session is traded; no reversal re-entry. Both sessions can trade on the same day.
- **Entry**: market at the next M15 open (no stop/limit order variants, to avoid extra trials).
- **Stop**: `stop_fraction` (0.5) of the range back inside from the broken side: the range midpoint. Planned risk = trigger close minus stop.
- **Target**: `rr` (2.0) x planned risk.
- **Exit**: stop, target, the session exit time, or the global backstop (everything flat at 20:45 UTC; news rules: no entries from 30 min before to 60 min after a high-impact event, positions closed 15 min before).
- No trend/indicator filter. Long and short are both traded.
- **Executability** (same as risk-manager): skipped when the stop is wider than the minimum lot allows at 1,000 USD / 1% risk (9.84 USD) or narrower than 5 x spread. Counted and reported.

## Parameters (`params.toml`)
`or_bars` 2, `rr` 2.0, `stop_fraction` 0.5, plus the two session tables. Conventional values; not optimized. The parameter-sensitivity test varies the three numbers by +/-25%.

## Pre-registered criteria (fixed before the run)
- The standard criteria in `config/backtest.toml [criteria]`: >= 30 trades, PF >= 1.2, drawdown inside the risk limit, >= 60% profitable periods, PF >= 1.0 at 2x costs, >= 60% of parameter variants positive, **random-baseline p <= 0.05**, holdout PF >= 1.0.
- **Side check**: long and short must each have positive total R in-sample.
- The per-session split (London / New York) is **descriptive only**. Any strategy that keeps only one session is a new trial with its own spec; the winning half of this one is not to be cherry-picked.
- **At most one relaxation, in writing, before it is run; no version C.** Not expected to be needed (the range-window design should give hundreds of candidate triggers). If the strategy fails the criteria it is retired.
- Holdout stays unopened until the in-sample criteria pass and the variant is frozen.

## Result (in-sample, XAUUSDm M15, 2024-11 to 2026-03; news calendar and random baseline applied; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 463 / 35.9% (break-even for a 2R target is 33.3% before costs) |
| Gross R / net R | +9.2R (+0.02R per trade) / -23.7R (-0.051R per trade) |
| Profit factor / PF at 2x costs | 0.92 / 0.70 |
| Max drawdown | 29% (limit 10%) |
| Profitable time slices | 2 of 5 |
| Parameter variants with positive expectancy | 0 of 6 |
| Random baseline | strategy -0.051R vs random -0.103R (std 0.06), **p = 0.21**, z = 0.85: not distinguishable from random entries |
| EURUSDm control | PF 0.71 |
| Skipped as too wide for the minimum lot | 256 signals (vs 463 taken) |
| Side check | BUY -8.5R, SELL -15.2R: **both negative, fails** |

- **Failed**: PF, drawdown, profitable slices, cost stress, parameter neighbours, random baseline, side check. Per the pre-registered rule it is retired; no version C.
- **Descriptive split (not a basis for a new strategy)**: London -37.9R (262 trades, -0.145R each), New York +14.2R (201 trades, +0.071R each). Choosing "New York only" now would be picking the better half after seeing the data; it would be a new trial with a new spec and a heavier multiple-testing penalty, not a rescue of this one.
- **Cost is the main killer**: average cost 0.071R per trade (spread + slippage against a 4-10 USD stop). The gross edge (+0.02R) is smaller than the cost. The tight stop that makes the trade executable at 1,000 USD is also what makes cost large in R.

## Expected failure modes
- False breakouts: gold often sweeps one side of the opening range and reverses (many 1R losses; a 2R target needs a win rate above ~36%).
- Range width varies a lot between days; a wide range means a wide stop that is skipped (hidden selection toward quiet days).
- On 08:30 ET data days (NFP, CPI) the New York range is the news spike; the news rules block entries until 60 minutes later, so those days are mostly skipped.
- Only ~2 years of M15 history, mostly a strong uptrend: long trades may carry the result (hence the side check).

## What would falsify it
The standard criteria plus the side check. A result where random entries with the same stops, targets and time windows do as well (baseline p high) means the opening-range trigger adds nothing.

## Selection note (data-snooping)
Setups tried on this gold history: `donchian_trend`, `bollinger_range`, `ema_pullback` (v2), `ema_pullback_loose`, and this one = 5 setups; 9 strategy variants in total. All earlier ones failed and none was distinguishable from random entries. Read any pass accordingly.

## Known simplifications
Bar-based fills (stop assumed before target inside a bar). No volume filter. Sessions are fixed wall-clock times; early closes and bank holidays (e.g. UK holidays) are not modeled. The execution bot does not yet support take-profit, per-session exits or news flat for this profile.
