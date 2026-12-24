# handbook_exits: early-exit rules on handbook_bot `multi` entries (trials 41-46)

Pre-registered 2026-12-24, before any run. User: when a trade that was going to TP reverses back near the entry (keeping 20-30%), take the profit, close, and open the next trade. Running bots are not changed.

## Rules (long; short is mirrored). M15 bars, the timeframe handbook_bot manages on
- **A** close below the latest confirmed swing low formed while holding → exit next open.
- **C** after +1R, stop to entry.
- **D** target at +1R instead of the book's.
- **E** after +1R, stop to entry, then up to each higher swing low.
- **F** rule A only when that close is at least +0.5R in profit.
- **G** (the user's idea; the 50% arm level is Claude's assumption) after price covers 50% of the way to TP, the stop moves to 25% of the way to TP.
- Lab rule B (back through the entry zone) is not tested: the order plan does not keep the zone edges.

A moved stop applies from the next bar; SL before TP inside a bar; costs, swap, news and the 20:45 close as in `handbook_bot/backtest.py`.

## Two views
1. **Paired (decides):** the entries of the `hold` backtest, each resolved under every rule.
2. **Replay (descriptive):** a full backtest per rule, so an early close frees the slot for the next signal ("close and open a new one"; day limits of the book still apply).

## Decision (fixed)
**Better than hold** only if: at least 100 paired trades, mean difference in net R > 0 with t >= 2.65 (six comparisons, clustered by day), and difference > 0 both before and from 2025-09-15. Profitable only if the rule's own mean R > 0 with t >= 2.65. `multi` had not been backtested before; its `hold` result is reported as it comes.

## Result (2026-12-24)
1,569 paired trades, 2022-09-29 to 2026-12-21. **No rule is better than hold; none is profitable.**

| Rule | Win | Mean R | Diff vs hold (t) | Replay: orders, net R, USD from 10,000 |
|---|---|---|---|---|
| hold | 43.1% | +0.001 | - | 1,569, +1.2, -477 |
| A | 40.2% | -0.018 | -0.019 (-1.4) | 1,674, -42.3, -3,974 |
| C | 39.5% | +0.004 | +0.003 (0.4) | 1,583, -6.9, -1,356 |
| D | 48.8% | -0.020 | -0.021 (-1.6) | 1,659, -39.6, -3,883 |
| E | 43.5% | +0.002 | +0.002 (0.2) | 1,602, -7.8, -1,669 |
| F | 43.7% | +0.002 | +0.002 (0.5) | 1,565, -12.4, -1,829 |
| G | 52.6% | -0.024 | -0.024 (-1.7) | 1,694, -46.9, -4,215 |

First backtest of `multi`: about break-even (+0.001R per trade, se 0.027). Full numbers: `report.json`.
