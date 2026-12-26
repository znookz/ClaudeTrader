# winrate_lab: five high-win-rate ideas on currencies, indices and gold (trials 48-52)

Pre-registered 2026-12-26, before any return, win rate or P/L was computed on this data. Requested by the user: find a bot idea with a higher win rate that ends most months in profit.

## Why win rate alone is not the target
Win rate can be set freely by the exit distance (lessons: `lab_exits` 36% -> 44%, `recovery_bot` 92-98% winning days, both losing). So a trial needs a high win rate AND a profit factor AND a result that random entries with the same stops, holding times and costs do not reach.

## Data (new)
MT5 now serves M15/H1 from 2017 (before: gold M15 from 2022-09). `data/research/`, fetched 2026-12-26. Used from 2017-05-02 (first day with stored spreads); indices from 2019-07. GBPJPY is excluded (stored spread is 0 until 2021), BTC is not used.
- In-sample: up to 2023-12-31. Holdout: 2024-01-01 to 2026-12-24.
- Not fully unseen: gold from 2022-09 (M15) and gold/EURUSD H1-H4 back to 2016 were used by other strategies. The nine crosses and eight indices were never used.

## Trials (rules in `strategies/<name>/spec.md`)
| No. | Name | Symbols | Idea |
|---|---|---|---|
| 48 | `night_revert` | 9 crosses | fade M15 Bollinger stretches in the quiet hours after the New York close |
| 49 | `index_dip` | 8 indices | buy a 2-day RSI dip above the 200-day average, sell the bounce |
| 50 | `cross_daily_revert` | 9 crosses | the same dip/bounce rule on both sides, no trend filter |
| 51 | `gold_dip` | gold | trial 49's rule unchanged on gold (silver is reported as a control) |
| 52 | `weekend_gap` | 18 FX pairs, gold, silver | trade the Sunday gap back toward the Friday close |

## Method
- Engine `tools/backtest/engine.py`, costs from `config/backtest.toml` (spread per bar, slippage 0.5x, 1x on stops), broker swap, US news blackout of 4 hours either side for new entries.
- Stored bar spread is the minimum of the bar; bars from 16:45 to 19:00 New York are charged 3x. No rule enters in that window.
- Each symbol trades independently, one position per symbol; trades are pooled with equal weight in R. This is more positions at once than `config/risk.toml` allows (one), so a pass still needs a user decision about limits.
- Random baseline: 500 runs; same trades per symbol, same long/short mix, same holding times and the strategy's own stop formula at the random bar; random bars come from the hours (and trend state) in which the strategy may enter.
- Orders whose stop is narrower than 5 spreads are skipped (`config/risk.toml`). Random entries of `weekend_gap` have no target, only the same holding times.
- Months: net R by exit month, a month without trades is not counted as positive.

## Criteria (all must hold in-sample, pooled)
Values in `config/winrate_lab.toml [criteria]`: trades >= 100 (gold_dip 40), win rate >= 60%, PF >= 1.2, random p <= 0.01 (0.05 / 5 trials), costs x2 PF >= 1.0, conservative swap PF >= 1.0, >= 60% of 5 time slices positive, >= 60% of the +/-25% parameter variants positive, >= 60% of symbols positive, >= 60% of months positive.

## Decision (fixed)
- Any criterion fails -> **NOT SUPPORTED**. Holdout stays closed, no parameter is changed, no symbol is picked out.
- All hold -> holdout opened once: trades >= 40, win rate >= 55%, PF >= 1.1, positive net R -> **SUPPORTED** = worth a demo test, not "profitable".
- Follow-up ideas suggested by these results are new trials with new numbers.

## Round 2 (trials 53-55)
Registered 2026-12-26 after the round 1 in-sample results and before any run of these three. The holdout is still closed for everything.

| No. | Name | Symbols | Why |
|---|---|---|---|
| 53 | `index_ibs` | US500, USTEC, US30, DE30, JP225 | `index_dip` beat random entries (p 0.008) with 66% wins but PF 1.15; a related signal that fires more often |
| 54 | `index_gap_fade` | the same five | no overnight financing |
| 55 | `gold_night_revert` | gold | `night_revert` was positive before costs; gold is much cheaper relative to its range |

- The five indices were chosen by cost, not by result: in-sample median spread at most 5 bp of price. UK100, AUS200 and HK50 cost 8-12 bp.
- Eight trials today, so the random-baseline limit is 0.05 / 8 = 0.006.
- Correction for trial 53: today's swap is a fixed number of points, but index prices were about half as high in 2020. The swap is scaled with the price, otherwise the old years are charged double. The conservative case (10% per year) is unchanged.
- All other criteria and the decision rule are as above. Round 1 results stay as they are.

## Trial 56 `index_dip_history`: is the dip effect real outside 2019-2023?
Registered 2026-12-26 after rounds 1 and 2, before any price of these two series was read. Not a rescue of trials 49 or 53: their verdicts and their closed holdout stay.
- Data: FRED daily closes `NASDAQ100` and `NIKKEI225`, 1990-01-01 to 2019-07-15 (ends where trial 49 starts). Closes only, so the RSI rule of `index_dip` can be tested, `index_ibs` cannot.
- Rule and parameters of `index_dip`: close above its 200-day average and RSI(2) < 10 -> buy at that close; sell at the first close above the 5-day average, or after 10 trading days. No stop (needs highs and lows), so results are in percent of price, not R.
- Costs: 7 bp per round trip (spread and slippage of 2020-2023) plus financing of 9.4% per year on calendar days held (today's USTEC swap). Higher than the real cost in most of these years.
- Random baseline: 2,000 runs of the same number of trades and holding times per index on random days above the 200-day average.
- Criteria: trades >= 100, win rate >= 60%, PF >= 1.2, random p <= 0.0055 (0.05 / 9 trials), both indices positive, at least 60% of 5 time slices positive.
- Decision: all hold -> the effect is **SUPPORTED** on independent data, which justifies a demo forward test of `index_ibs` / `index_dip` at small risk. Any fails -> **NOT SUPPORTED** and none of today's ideas is recommended. No third index or other period is tried afterwards.
- Also reported, not a criterion: the same test with entry and exit one day later (a reader who cannot trade at the close).

## Results (2026-12-26): all nine trials NOT SUPPORTED
Each was run once after its registration commit (`c3622f1`, `29d34df`, `89171ee`). The holdout 2024-2026 was not opened for any of them.

| No. | Trades | Win | Break-even win | Mean R (se) | PF | Gross R | Random p | Months positive | Criteria failed |
|---|---|---|---|---|---|---|---|---|---|
| 48 `night_revert` | 13,106 | 45.1% | 66.0% | -0.214 (0.006) | 0.43 | +478 | 0.002 | 0% | 8 of 10 |
| 49 `index_dip` | 213 | 66.2% | 63.1% | +0.023 (0.031) | 1.15 | +17.7 | 0.008 | 55% | 3 (PF, costs x2, months) |
| 50 `cross_daily_revert` | 1,739 | 61.4% | 63.5% | -0.013 (0.010) | 0.92 | +33.8 | 0.010 | 50% | 7 |
| 51 `gold_dip` | 41 | 58.5% | 60.5% | -0.014 (0.071) | 0.92 | -0.3 | 0.72 | 23% | 9 |
| 52 `weekend_gap` | 865 | 47.5% | 61.3% | -0.126 (0.019) | 0.57 | -17.5 | 1.00 | 31% | 9 |
| 53 `index_ibs` | 426 | 66.0% | 61.1% | +0.029 (0.019) | 1.24 | +26.1 | 0.018 | 60% | 2 (random p, costs x2) |
| 54 `index_gap_fade` | 2,221 | 46.3% | 57.4% | -0.150 (0.016) | 0.64 | -87.1 | 0.996 | 9% | 9 |
| 55 `gold_night_revert` | 2,235 | 52.9% | 64.1% | -0.123 (0.014) | 0.63 | +11.1 | 0.42 | 16% | 9 |

Trial 56 `index_dip_history` (percent of price, not R): 391 trades, win 64.2%, PF 1.29, random p 0.0175 (limit 0.0055), NASDAQ100 +0.50% per trade (se 0.14, PF 1.85, 236 trades), NIKKEI225 -0.22% (se 0.21, PF 0.78, 155 trades). Failed: random p, both indices positive.

- The net R of every non-target exit was recomputed by a second implementation (`Case.fixed_exit`) and agreed with the engine to 1e-12.
- Lead, not evidence: Nasdaq-100 carries both index results (trial 53: +11.8R of +12.4R; trial 56: the only positive index). It was picked out after seeing the results. Testing it alone needs a new trial number, rules fixed first, and data not used here: the closed holdout (once) or bars after 2026-12-26.
- Feasibility of the index trades today: the minimum lot with a 3 x ATR stop risks 60 USD (US500) to 122 USD (US30), USTEC 117 USD. That is 6-12% of 1,000 USD.

## Trial 57 `nasdaq_ibs`: buying Nasdaq-100 dips on the closed holdout
Registered 2026-12-26 at the user's request, before any return after 2023-12-31 was computed for an index. The only things seen from that period are spreads per year, today's price and today's ATR.

- **Why a new trial**: Nasdaq-100 was picked out after seeing trials 53 and 56, so those results do not count as evidence for it. Only the unseen period decides.
- **Rule**: `index_ibs` unchanged (hash checked by the code), USTEC only. Last closed day above its 200-day average and IBS < 0.2 -> buy at 19:00 New York; exit after a day with IBS > 0.8 or 230 H1 bars; stop 3 x ATR(14).
- **Why this rule and not `index_dip`**: the holdout needs at least 40 trades. `index_dip` made 29 USTEC trades in the 4.5 in-sample years, so about 20 are expected here; `index_ibs` made 99, so about 70. Only this one rule is run on the holdout. `index_dip` is not run, not even for information.
- **Data**: entries from 2024-01-01 to the last stored bar (2026-12-24). Earlier bars are used only to warm up the averages; the test starts without an open position. A position still open at the end is closed at the last price.
- **Costs**: as before; today's swap scaled to the median price of the test period. Random baseline: 2,000 runs, long entries on days above the 200-day average, same count and holding times. The rise of the index in these years therefore does not count as skill.

| Criterion (all must hold) | Limit |
|---|---|
| Trades | >= 40 |
| Win rate | >= 60% |
| Profit factor | >= 1.2 |
| Random p (one test on unseen data) | <= 0.05 |
| Costs x2, profit factor | >= 1.0 |
| Swap 10% per year, profit factor | >= 1.0 |
| Net R without the best trade | > 0 |
| Positive calendar years | >= 2 of 3 |

Months, drawdown and USD are reported but are not criteria: one index gives about two trades per month.

**Decision (fixed)**: all hold -> **SUPPORTED** = worth a demo test, which is a separate decision of the user. Any fails -> **NOT SUPPORTED** and buying index dips is closed as an idea on historical data: no other rule, index, period or parameter is tried on this holdout.

**Limit**: with about 70 trades and a spread of about 0.31R per trade (USTEC in-sample) the standard error is about 0.037R. Only an edge of roughly +0.06R per trade over random entries would be detected; a fail does not prove the edge is zero.

### Result of trial 57 (opened once, 2026-12-26 05:35 UTC, registration `46f846a`): NOT SUPPORTED
| Criterion | Value | |
|---|---|---|
| Trades >= 40 | 80 | pass |
| Win rate >= 60% | 68.8% (break-even 62.4%) | pass |
| PF >= 1.2 | 1.33 | pass |
| Random p <= 0.05 | 0.164 (random +0.001R) | **fail** |
| Costs x2 PF >= 1.0 | 1.07 | pass |
| Swap 10% PF >= 1.0 | 1.29 | pass |
| Net R without the best trade > 0 | +2.6 | pass |
| Positive years >= 2 of 3 | 2 (2024 +0.7, 2025 +3.0, 2026 -0.4) | pass |

- Net +3.3R in three years, +0.042R per trade (se 0.045), 56% of months positive. In-sample it was +0.119R: about a third was left on unseen data.
- The index rose 66% in the period, but random long entries with the same rules, financing and holding times ended at zero, so a positive result was not automatic.
- If the true edge is +0.04R per trade, about 580 trades (over 20 years at 27 per year) are needed to confirm it. A demo test of this rule would not answer the question in a useful time.
- As registered, buying index dips is closed as an idea on historical data.

## Round 3 (trials 58-63): trend, breakout and calendar ideas, measured against the user's goal
Registered 2026-12-26, before any return or P/L of these six was computed (only signal counts and stop widths were looked at). The user's goal: at least 100 USD per month from 1,000 USD, that is 10% per month.

| No. | Name | Symbols | Idea |
|---|---|---|---|
| 58 | `btc_trend` | BTC | 20-day breakout both ways, exit on a 10-day break; the most volatile market here |
| 59 | `trend_multi` | 28 (no BTC, no GBPJPY) | 12-month time-series momentum, monthly, spread over many markets |
| 60 | `index_noise_breakout` | US500, USTEC, US30 | intraday move beyond its usual size for that time of day continues; flat at the close |
| 61 | `london_break` | 7 majors, EURJPY | first M15 close outside the Asian range during the London morning |
| 62 | `gold_night` | gold | buy at 19:00, sell at 03:00 New York every night |
| 63 | `turn_of_month` | US500, USTEC, US30, DE30, JP225 | long over the last trading day and the first three of the month |

- **Method** as above: same engine, costs, news blackout, in-sample up to 2023-12-31, sensitivity, slices, conservative swap (BTC 15% per year).
- **Changed criteria, and why**: win rate is reported but not required. Trend and breakout rules win fewer than half of their trades by design; the break-even win rate and PF decide. Months positive >= 50% to show an edge; the 60% limit moves to the goal test below. Random p <= 0.008 (0.05 / 6). `btc_trend` needs 40 trades. All other criteria are unchanged.
- **Random baseline** of trials 60 and 61: random days at the same clock time, so that random trades do not stay open overnight and pay costs the strategy never pays. Trial 62 is compared with buying at other hours of the day, trials 58, 59 and 63 with other days.
- **Not independent**: trial 61 is the fifth breakout idea (four failed on gold), trial 59 is the diversified version of trial 47, trials 60 and 63 use indices already used in rounds 1 and 2.
- **Known beforehand**: that BTC and stock indices rose strongly over these years is common knowledge. The random baseline keeps the same buy/sell mix, so the rise alone does not pass.

### Goal test (`target.py`, values in `config/winrate_lab.toml [target]`)
Fixed USD risk per trade, chosen so that the average month is exactly +100 USD. 10,000 paths of 12 real months drawn with replacement, starting at 1,000 USD with no withdrawals.
**Goal reachable** only if all hold: average month positive, account at or below 500 USD in at most 10% of the paths, at least 60% of months positive, and the minimum lot fits into the needed risk. The goal test is only a claim about the future if the trial also passes the edge criteria.

What the goal requires in general (normal daily returns, 10% average month, fixed share of equity):
| Yearly return / yearly volatility | Chance of losing half within 12 months | Months positive |
|---|---|---|
| 0.5 | 89% | 56% |
| 1.0 (a good fund) | 40% | 61% |
| 1.5 | 10% | 67% |
| 2.0 | 1% | 72% |

### Decision (fixed)
- Any edge criterion fails -> **NOT SUPPORTED**: no parameter change, no picking of symbols, sides or hours, holdout stays closed.
- All hold -> holdout opened once: trades >= 40 (BTC 20), PF >= 1.1, positive net R. The holdout of the index trials excludes USTEC, because trial 57 closed that period for it.
- Supported and goal reachable -> proposed to the user for demo. Supported but goal not reachable -> reported with the monthly profit that is realistic at the configured risk limit.

## Trial 64 `eth_trend`: does the `btc_trend` rule work on a second coin?
Registered 2026-12-26 after the round 3 results (below) and before any return of ETHUSD was computed (only bar counts, spread and swap were read). Not a rescue: trial 58 stays NOT SUPPORTED and its holdout stays closed.
- **Why**: `btc_trend` failed only on months, but 39R of its 50R came from one trade (2020-10 to 2021-03). A second market shows whether the rule or that one trade made the result.
- **Rule**: `btc_trend` with the same parameters (hash compared) on ETHUSDm, 2018-02 to 2023-12-31. ETH is the only other coin that can be traded on this account.
- **Criteria**: trades >= 40, PF >= 1.2, random p <= 0.05 (one replication test), costs x2 PF >= 1.0, conservative swap PF >= 1.0, positive slices >= 60%, positive variants >= 60%, net R without the best trade > 0. Months are judged in the goal test only.
- **How to read it**: ETH and BTC move together and both rose in 2020-21, so a pass is weak support (same bull market). A fail means the BTC result rests on one trade.
- **Decision**: fails -> crypto trend is closed as an idea on this period. Holds -> a new registered trial may open the 2024-2026 holdout for BTC and ETH once; that is a decision of the user.

## Results of round 3 and trial 64 (2026-12-26): all seven NOT SUPPORTED
Each was run once after its registration commit (`32655df`, `0ddaab2`). The holdout 2024-2026 was not opened for any of them.

| No. | Trades | Win | Break-even win | Mean R (se) | PF | Gross R | Net R | Random p | Months positive | Criteria failed |
|---|---|---|---|---|---|---|---|---|---|---|
| 58 `btc_trend` | 54 | 40.7% | 16.1% | +0.922 (0.755) | 3.57 | +54 | +49.8 | 0.008 | 27% | positive months |
| 59 `trend_multi` | 265 | 30.2% | 54.3% | -0.266 (0.102) | 0.36 | -4 | -70.5 | 0.782 | 14% | profit factor, random p, costs x2 PF, conservative swap PF, positive slices, positive variants, positive symbols, positive months |
| 60 `index_noise_breakout` | 2,529 | 34.1% | 38.2% | -0.019 (0.006) | 0.84 | +59 | -47.6 | 0.002 | 43% | profit factor, costs x2 PF, conservative swap PF, positive slices, positive variants, positive symbols, positive months |
| 61 `london_break` | 9,362 | 39.8% | 45.4% | -0.101 (0.011) | 0.80 | +104 | -945.7 | 0.681 | 26% | profit factor, random p, costs x2 PF, conservative swap PF, positive slices, positive variants, positive symbols, positive months |
| 62 `gold_night` | 1,705 | 46.1% | 50.6% | -0.019 (0.007) | 0.83 | +10 | -32.4 | 0.369 | 35% | profit factor, random p, costs x2 PF, conservative swap PF, positive slices, positive variants, positive symbols, positive months |
| 63 `turn_of_month` | 262 | 51.9% | 48.5% | +0.024 (0.028) | 1.14 | +16 | +6.2 | 0.168 | 53% | profit factor, random p, costs x2 PF |
| 64 `eth_trend` | 55 | 38.2% | 23.4% | +0.430 (0.398) | 2.02 | +29 | +23.7 | 0.016 | 27% | positive slices |

### Goal test: 100 USD per month from 1,000 USD
| No. | Average month at 1% risk per trade | Risk per trade needed for the goal | Account halved within 12 months at that risk | Goal reachable |
|---|---|---|---|---|
| 58 `btc_trend` | +7 USD | 14% | 11% | no |
| 59 `trend_multi` | -10 USD | none: loses on average | - | no |
| 60 `index_noise_breakout` | -9 USD | none: loses on average | - | no |
| 61 `london_break` | -118 USD | none: loses on average | - | no |
| 62 `gold_night` | -4 USD | none: loses on average | - | no |
| 63 `turn_of_month` | +1 USD | 85% | 74% | no |
| 64 `eth_trend` | +3 USD | 30% | 45% | no |

- `btc_trend` failed one criterion (months, 27% positive), but one trade (2020-10-10 to 2021-03-25, +39.3R) is 79% of its profit. Without it +10.5R (PF 1.54), without the best three -2.0R. Its p-value (0.008) sits exactly on the limit.
- `eth_trend` won in the same bull market (+20.0R of +23.7R in one trade over the same months) and was negative in 2019, 2022 and 2023. As registered, crypto trend is closed as an idea on this period.
- `index_noise_breakout` is a real effect before cost (+59R gross, random p 0.002) that is smaller than its cost (0.023R against 0.042R per trade).
- `trend_multi`: EURJPY alone lost 40.8R because today's swap (-458.5 points per day) is an outlier applied to years of holding. The verdict does not depend on it: the gross result is already -4.1R and the 3% swap case has PF 0.24.
- Check of the second P/L implementation: equal to 1e-13 except two of 9,362 `london_break` trades (0.97R together), where the low equals the stop to the last digit and rounding decides whether it is touched. The engine counts the stop, the worse case.

## Round 4 (trials 65-67): ideas with a known cause, against a goal of 1-2% per month
Registered 2026-12-26, before any return or P/L of these three was computed. The user lowered the goal to 1-2% per month (10-20 USD from 1,000 USD) and asked for new ideas, rules locked first, no bot.

**How the ideas were chosen**: not by looking at charts, but by (1) a published effect with a reason why somebody keeps paying for it, (2) a published size at least 1.5 times the round-trip cost on this account, (3) enough trades to see it. Cost relative to daily range is lowest in GBPUSD, gold, EURUSD and USDJPY (2.0-2.5%).

| No. | Name | Markets | Idea and source |
|---|---|---|---|
| 65 | `fix_reversal` | EURUSD, GBPUSD, USDJPY | the dollar rises before the daily currency fixings and falls after them, because dealers hedge a steady demand for dollars (Krohn, Mueller, Whelan, Journal of Finance 2024, data 1999-2019) |
| 66 | `gotobi` | USDJPY | Japanese importers buy dollars at the 9:55 Tokyo fixing on the 5th, 10th, ... 30th (Bessho, Sugimoto, Suzuki 2023, data 2018-2020) |
| 67 | `pairs_revert` | 5 pairs of related markets | the gap between two related markets that is unusually wide closes again; evidence in the literature is mixed |

**Trial 65: which legs.** Published average move in bp per day (yearly figure / 251) against this account's round trip (two spreads, 2021-2023). Only legs at 1.5 times or more are traded.
| Leg (New York time) | EURUSD (cost 1.5) | GBPUSD (1.3) | USDJPY (1.5) |
|---|---|---|---|
| after Tokyo fixing until 02:00, dollar falls | 2.3 -> buy | 1.3 no | 3.2 -> sell |
| 02:00 until the ECB fixing 08:15, dollar rises | 3.5 -> sell | 2.3 -> sell | 1.0 no |
| 11:00 (London fixing) until the close, dollar falls | 2.7 -> buy | 2.7 -> buy | wrong sign, no |

CHF, AUD, NZD and CAD fail the cost limit in every window. The published data overlaps ours in 2017-2019; 2020-2023 is after it.

- **Rules of 66**: buy at 03:00 Tokyo, sell at 10:00 (first bar open after the fixing), Tuesday to Friday; a payment day on a weekend moves to the Friday before; Japanese holidays are not known to the rule.
- **Rules of 67** (`pairs.py`, `config/winrate_lab.toml [pairs]`): US500/USTEC, US500/US30, DE30/STOXX50, DE30/FR40, gold/silver, equal money on both sides. Every day at 11:00 New York z = distance of the log price ratio from its 60-day average in standard deviations. |z| >= 2 -> trade back toward the average. Exit when the average is reached, after 20 days, or when the hourly close is 2 more standard deviations against the trade. Spread, slippage and swap are charged on both sides.
- **Dropped before any result**: Brent/WTI (round trip about 40 bp, contract rolls in the data), month-end equity hedging (80 observations cannot show it), carry (the broker pays no positive swap on any symbol), Bitcoin by hour (cost above the published size).
- **Real spreads checked**: average tick spread at the entry and exit times on 20 days in 2026 equals the stored bar spread (EURUSD 6.9 points, GBPUSD 8.9, USDJPY 10.0). At 16:30 it was up to 1.5 times higher, so the last leg ends at 16:00 instead of 17:00.
- **Seen before registration**: signal counts, stop widths, and for trial 67 also the mix of exit reasons (48 time, 54 stop, 41 average reached), which hints at the result. No rule was changed after that.

**Changed criteria, and why**: PF >= 1.2 cannot be reached by many small trades, even with the published size (about 0.025R per trade), so the yearly steadiness is judged instead. The published size is about twice the cost, so costs x1.5 replace costs x2.
| Criterion (all must hold, in-sample to 2023-12-31) | Limit |
|---|---|
| Trades | >= 60 |
| Daily net R above zero (one-sided p, trades of one day added up) | <= 0.017 (0.05 / 3) |
| Better than random entries (same count, side mix, holding times; trial 66: other days at the same time) | p <= 0.017 |
| Costs x1.5, net R | > 0 |
| Conservative swap, net R | > 0 |
| Positive time slices, parameter variants, markets | >= 60% each |
| **Goal**: risk per trade set so that the average month is +1%; 20% of the capital lost within 12 months in at most 10% of the paths; >= 60% of months positive; minimum lot fits | all |

**Decision (fixed)**: any criterion fails -> **NOT SUPPORTED**, no leg, pair or hour is picked out, holdout stays closed. All hold -> the holdout 2024-2026 is opened once: net R > 0, daily p <= 0.10, costs x1.5 net R > 0 (index pairs without USTEC). A pass there means worth a demo test, which the user decides.
Also reported: the chance of hitting the 10% drawdown stop of `config/risk.toml`. Trial 65 holds two positions at once, more than `max_open_positions = 1`; a pass would need a user decision about that limit.

### Results of round 4 (2026-12-26): all three NOT SUPPORTED
Run once after the registration commit `2bcc492`. The holdout 2024-2026 was not opened.

| No. | Trades | Win | Break-even win | PF | Gross R | Net R | Daily t | Random p | Months positive | Average month at 1% risk, 1,000 USD | Criteria failed |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 65 `fix_reversal` | 9,898 | 47.2% | 50.8% | 0.87 | +81.4 | -156.9 | -4.07 | 0.002 | 31% | -19.6 USD | daily t p, costs x1.5 net R, conservative swap net R, positive slices, positive variants, positive symbols, goal 1% per month |
| 66 `gotobi` | 399 | 55.6% | 54.2% | 1.06 | +13.7 | +2.4 | +0.45 | 0.014 | 51% | +0.3 USD | daily t p, costs x1.5 net R, conservative swap net R, goal 1% per month |
| 67 `pairs_revert` | 160 | 38.1% | 57.2% | 0.46 | -4.7 | -48.1 | -3.97 | 0.868 | 30% | -6.5 USD | daily t p, random p, costs x1.5 net R, conservative swap net R, positive slices, positive variants, positive symbols, goal 1% per month |

- **65**: the effect exists but is too small. Recomputed straight from bar opens (no stop, no news filter, no cost), all six legs move in the published direction, at 12-50% of the published size: EURUSD +0.84 / -1.25 / +0.55 bp, GBPUSD -1.16 / +0.33, USDJPY -0.45 bp per day. The size is the same in 2017-2019 and 2020-2023. The cost is 1.6-1.7 bp per leg. Without any cost the whole rule would make +1.0R per month.
- **66**: +2.1 bp before cost and 1.8 bp cost per trade; better than other days (p 0.014) but 0.03R per month is left. 1% per month would need 33% risk per trade.
- **67**: no closing of the gap even before cost (-4.7R); worse than random entries.
- Second P/L implementation agrees to 1e-13 in all three.

### What the 20 trials of today have in common (description, not a new test)
Average R per month before cost, with half the cost, and with full cost:
| Idea | Before cost | Half cost | Full cost |
|---|---|---|---|
| `night_revert` | +5.97 | -14.54 | -35.05 |
| `london_break` | +1.30 | -5.26 | -11.82 |
| `index_noise_breakout` | +1.11 | +0.11 | -0.90 |
| `fix_reversal` | +1.02 | -0.47 | -1.96 |
| `btc_trend` (one trade is 79% of the profit) | +0.77 | +0.74 | +0.71 |
| `index_ibs` | +0.58 | +0.43 | +0.28 |
| `turn_of_month` | +0.30 | +0.21 | +0.12 |
| `gotobi` | +0.17 | +0.10 | +0.03 |

At 1% risk per trade 1R is 1% of the account. No idea reaches 1R per month even if the cost were halved, so a cheaper account alone would not reach the goal.
