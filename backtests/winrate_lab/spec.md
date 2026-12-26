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
