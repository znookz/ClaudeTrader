trigger: judging or re-running the handbook_bot backtest (trial 26)

# handbook_bot - trading rules of the XAUUSD handbook, chapter 12 (trial 26)

Status: **NOT SUPPORTED (2026-12-22).** Pre-registered and committed (`3368497`) before the first backtest run; results at the end. The user asked for a bot that follows the handbook, independent of the existing one.

## Hypothesis
The mechanical rules of the handbook (setups 1 Buy, 2 Sell, 3 Breakout, 4 Retest, 5 Reversal, with G1-G8) have a positive expectancy on XAUUSDm M15 after spread, slippage and swap.

## Rules and parameters
Rules: `docs/BOT-PROMPT-XAUUSD-Python-MT5.md` (sections 3-10). Parameters: the example values of the book, in `config/handbook_bot.toml`. **Nothing is tuned**; no parameter may be changed because of a result without a new trial number. Choices that are not from the book: entries 00:00-20:45 UTC and forced close at 20:45 (user / project day-trading rule), slippage 0.10 USD per market or stop fill, news = CPI/NFP/FOMC from the project calendar, edge cases listed in `handbook_bot/README.md`.

## Primary run (one)
XAUUSDm, M15 mode, all setups, 10,000 USD, all stored M15 bars (2022-09-28 to 2026-12-22).

This whole period was already used by other gold trials of this project, so it is not a clean holdout. No parameter comes from it, but the reading below is still one of 26 looks at the same price history.

## Pre-registered decision (net R per trade)
- **NOT SUPPORTED**: mean <= 0.
- **SUPPORTED (still demo only)**: all of: at least 100 trades; mean - 1.96 x standard error > 0; PF >= 1.2; mean > 0 both before and from 2025-09-15.
- **INCONCLUSIVE**: anything else.

No random-entry baseline is run for this bot; a SUPPORTED reading would need one before being believed.

## Secondary runs (descriptive, no decision)
1,000 USD (effect of the minimum lot), M5 mode (about 17 months of M5 only), zero cost (shows gross result). Tables by setup, side, zone, year and hour are descriptive; choosing a subgroup from them is a new trial.

## Result (2026-12-22)
| Run | Trades | Net R | Notes |
|---|---|---|---|
| **Primary: M15, 10,000 USD, 4.2 years** | **3 (0 won)** | **-3.09R, mean -1.03R** | 2 Sell, 1 Retest, all stopped out |
| 1,000 USD | 1 (0 won) | -1.07R | minimum lot blocks more signals |
| M5 mode, 17 months | 4 (1 won) | -2.64R | descriptive |
| Zero cost | 3 (0 won) | -3.00R | cost is not the reason |

- **NOT SUPPORTED** by the pre-registered rule (mean <= 0). Three trades say almost nothing about the expectancy; what they do show is that the rule set hardly ever trades (about 0.7 orders per year).
- Funnel: 1,079 pullback plans, 279 sweeps, 79 signals with all chart conditions; 73 of them fail the reward side of G4 (53 RR < 1.5, 20 entry already beyond TP), the rest fail G8, lot size or timing. The TP is the highest high since the zone became available, which is usually close to the confirmation close.
- Because so few trades was suspicious, `tests/handbook/oracle.py` re-implements D1-D10 and setups 1-5 separately (no shared code). On the real data it finds the same 79 signals (time, setup, side, stop reference, target). G3/G4/G8 are covered by unit tests, not by the oracle.
- Repeat run identical; truncating the data at three dates leaves all earlier decisions unchanged (no look-ahead).
