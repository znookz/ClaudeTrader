# m5_stretch_revert - M5 stretch-and-revert scalp (trial 12)

Status: **RETIRED (failed in-sample, 2026-12-22)**. Spec written 2026-12-21 before any run; holdout never opened. Definitions are Claude's; not tuned afterwards.

## Hypothesis
Within a London/New York session, a sharp M5 move away from the intraday VWAP that is statistically stretched (distance large in ATR units and RSI extreme) tends to snap back part of the way within about 30 minutes. This is mean reversion on a very short horizon, a different horizon from `bollinger_range` (D1), which failed.

## Definitions (closed M5 bars; direction timeframe = M15 not used, `htf_bias = false`)
- **VWAP**: session VWAP reset at 07:00 UTC, using tick volume as weight.
- **Stretch**: (close - VWAP) / ATR(14) <= -`stretch_atr` (2.0) for a long, >= +2.0 for a short.
- **RSI(`rsi_period` 5)** <= `rsi_low` (15) for a long, >= `rsi_high` (85) for a short.
- **Reversal bar**: the signal bar closes back in the trade direction (long: close > open).
- **Session**: signal bar closes 07:30-19:00 UTC; flat at 20:45; news rules from `[intraday]`.

## Rules (decision at the close of the signal bar)
- **Entry**: market at the next M5 open.
- **Stop**: `stop_atr` (1.2) x ATR(14) beyond entry.
- **Target**: VWAP at decision time, capped at `max_rr` (1.5) x risk; skipped if reward < `min_rr` (0.8) x risk.
- **Time stop**: close at the open of bar `max_hold_bars` (6) after entry (30 minutes).
- One position at a time (the engine ignores entries while in a trade); no new signal within `cooldown_bars` (6) bars of the previous signal.

## Parameters (`params.toml`)
`stretch_atr` 2.0, `rsi_period` 5, `rsi_low` 15, `rsi_high` 85, `stop_atr` 1.2, `max_rr` 1.5, `min_rr` 0.8, `max_hold_bars` 6, `cooldown_bars` 6, `atr_period` 14. Conventional values; not optimized.

## Expected failure modes
- Trend days: stretch keeps stretching, the stop is hit repeatedly (the mean-reversion trap: high win rate, small wins, large losses).
- Cost: a 1.2 x ATR(M5) stop is only a few dollars on gold, so spread plus slippage may be 0.1R or more per trade.
- Tick volume is a weak weight for VWAP.

## What would falsify it
The criteria below, or random entries with the same stops, targets and 30-minute hold doing as well.

## Revision log (before any run)
- 2026-12-21 (code written, not run): cooldown is counted from the previous *signal*, not the exit, because a pure strategy function cannot know when a trade ended. The time stop is a new optional signal column `max_hold_bars` handled by the engine and the random baseline.

## Pre-registered criteria (fixed before any run)
Standard criteria of `config/backtest.toml [criteria]` (>= 30 trades, PF >= 1.2, drawdown within `risk.toml`, >= 60% profitable slices, >= 60% positive parameter neighbours, random-baseline p <= 0.05, cost x2 PF >= 1.0, news blackout applied). Plus: BUY and SELL must each be net positive (side check), and average cost must be below half of gross R per trade. No relaxation, no rescue variant (long-only, session-half, etc.). Holdout stays unopened until the in-sample criteria pass. Executability is counted and reported (stop >= 5 x spread; max stop for the minimum lot at the account size).

## Selection note
Trial 12 of the multiple-testing tally (11 earlier variants all retired, see `llm-docs/lessons.md`). With 14 variants a single p < 0.05 is expected by chance about 0.7 times; read p together with the side check and cost stress, not alone. Planned comparison account: GoldTest02 (10,000 USD demo) against GoldTest01 running smc_fvg.

## Result (in-sample, XAUUSDm M5, 2026-04-10 to 2026-10-06; only ~8 months of M5 exist in MT5, so the in-sample is ~4 months; news calendar applied; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 44 / 38.6% |
| Net R / per trade | -10.8R / -0.246R |
| Gross R / avg cost per trade | -7.1R / 0.084R |
| Profit factor / at 2x costs | 0.586 / 0.394 |
| Max drawdown | 10.45% (limit 10%) |
| Random baseline | p = 0.880 (random mean -0.082R) |
| EURUSDm control PF | 0.736 |

- **Failed** the pre-registered criteria (PF < 1.2, profitable slices, cost stress, parameter neighbours; see the report in `backtests/m5_stretch_revert/`). Retired; no variant, no rescue.
- Gross R is already negative before costs, so costs are not the whole story. Trades per day in-sample: about 0.7 (63 trading days assumed), i.e. not clearly more frequent than `smc_fvg` (~0.6 per day).
- The sample is short (about 4 months): the verdict is "no support", not "proven useless".
