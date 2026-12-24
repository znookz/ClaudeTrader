# lab_exits: early-exit rules on lab_bot entries (trials 35-37)

Pre-registered 2026-12-24, before any run. Requested by the user: close a trade before the stop when the chart looks like it is reversing. Does not change any running bot.

## Question
On the same entries, does an early-exit rule give a better result per trade than leaving the trade to SL / TP / 20:45 UTC?

## Method
- Entries: `lab_bot` replay with its live rules (`config/lab_bot.toml`), so the same signals, gates, SL and TP. The replay balance is set very high so the daily loss limit never changes which entries are taken (at 0.01 lot it does not bind on the real account either).
- Each entry is then resolved four times, independently: `hold`, `A`, `B`, `C`. Paired comparison, so slot limits cannot give one rule different trades.
- Daily-limit closes are not applied in the resolution (same for all four).
- Costs: bar spread and `replay.slippage` per side.
- Data: XAUUSDm M1, up to 1,000,000 bars from MT5. Window `old` = before 2026-09-11 (never used by lab_bot). Window `trial30` = 2026-09-11 to 2026-12-23. The partial day 2026-12-24 is excluded.

## Rules (long; short is the mirror image)
All M1. A rule exit fills at the next bar's open; SL and TP inside a bar are checked first.
- **A, structure broken:** M1 closes below the latest confirmed swing low (window `signals.swing_window_m1`) whose pivot bar formed at or after the entry bar.
- **B, back through the entry zone:** M1 closes below the lower edge of the zone that gave the signal (for a break setup, the broken level).
- **C, stop to entry:** after a bar reaches entry + 1R, the stop moves to the entry price from the next bar. TP stays.

## Decision (fixed)
A rule is **better than hold** only if all of these hold:
1. Pooled mean difference in R per trade (rule minus hold) > 0 with t >= 2.4, standard error clustered by day (three comparisons).
2. The difference is > 0 in both windows.
3. The difference is > 0 in every calendar year.

Otherwise: **not shown**. Being better than hold is not being profitable: a rule is profitable only if its own mean R > 0 with t >= 2.4.

Nothing here changes a bot. Adopting a rule is a separate user decision.

## Result A-C (2026-12-24)
19,295 entries, 2024-02-27 to 2026-12-23. **None is better than hold; none, including hold, is profitable.**

| Rule | Win | Mean R | Diff vs hold (t) | USD at 0.01 lot |
|---|---|---|---|---|
| hold | 35.9% | -0.134 | - | -7,122 |
| A | 32.8% | -0.145 | -0.011 (-2.05) | -7,843 |
| B | 27.3% | -0.148 | -0.014 (-2.85) | -8,205 |
| C | 30.4% | -0.136 | -0.002 (-0.51) | -7,300 |

A and C were ahead of hold in the `trial30` window only (+0.017R t 1.3, +0.018R t 1.8) and behind on the much longer `old` window. Full numbers: `report.json`, `trades.csv`.

## Profit-taking rules (trials 38-40), pre-registered 2026-12-24 after seeing A-C
User: there must be a point to give up the full TP and secure profit. Same entries, data, costs and decision as above (`--set profit`). Since A-C were already seen on this data, a pass here would be weaker evidence.
- **D, nearer target:** TP at +1R instead of 1.5R.
- **E, trailing:** after a bar reaches +1R the stop moves to entry, then up to each higher confirmed M1 swing low formed while holding (short: mirrored). TP stays.
- **F, cut the reversal while in profit:** rule A's swing break, only when that bar closes at least +0.5R in profit.

## Result D-F (2026-12-24)
Same 19,295 entries. **None is better than hold; none is profitable.**

| Rule | Win | Mean R | Diff vs hold (t) | USD at 0.01 lot |
|---|---|---|---|---|
| D (TP 1R) | 44.2% | -0.136 | -0.001 (-0.25) | -7,570 |
| E (trailing) | 36.5% | -0.137 | -0.003 (-0.70) | -7,288 |
| F (cut in profit) | 37.4% | -0.138 | -0.004 (-1.67) | -7,425 |

Full numbers: `report_profit.json`.
