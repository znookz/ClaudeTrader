# smc_signal - trend + RSI + (CHoCH/Order Block or FVG) signal program (trial 16)

Status: **FAILED in-sample (2026-12-22); running on demo by user decision for data collection only.** Spec and criteria committed (`8057421`) before the run; holdout never opened. Definitions are Claude's; not tuned afterwards.

## Why this exists
The user asked for a program that "looks at the trend, the RSI, CHoCH+OB and FVG and trades whenever there is a signal", like a signal-service. This spec turns that into fixed numbers. It is a **union of two setups that already failed on their own** (`smc_choch_ob`: 19 trades, PF 0.54 on 2 years; `smc_fvg`: PF 0.77 and gross -16R on 4.2 years) plus two filters. The expectation is therefore failure; it is run because the user wants a forward test on demo, and the backtest says what to expect.

## Rules (decision at the close of the M15 signal bar; all inputs closed bars)
- **Trend**: last closed H1 bar in an up regime (close > EMA50, EMA20 > EMA50, EMA20 rising over 3 bars) allows longs only; down regime allows shorts only; otherwise no trade (same definition as `smc_fvg`).
- **RSI gate**: Wilder RSI(`rsi_period` 14) of M15 closes at the signal bar. A long needs RSI <= `rsi_long_max` (70); a short needs RSI >= `rsi_short_min` (30). Purpose: do not enter into an already exhausted move. No oversold/overbought reversal rule.
- **Setup A, CHoCH + Order Block**: exactly as `smc_choch_ob/spec.md` (swing_window 5, ob_search_bars 3, limit at the middle of the order block).
- **Setup B, FVG retest**: exactly as `smc_fvg/spec.md` (min_gap_atr 0.3, impulse_body_atr 1.0, limit at the middle of the gap).
- **Signal**: A or B passes trend and RSI. If both give a signal on the same bar and side, A is used and the reason lists both ("CHoCH+OB+FVG"); if they point in opposite sides on the same bar, no trade.
- **Order, stop, target, news, session, executability**: as the chosen setup (limit valid 16 bars, stop beyond the impulse candle / order block + 0.1 ATR, target 2R, session 07:00-19:00 UTC, flat 20:45 UTC, news rules of `[intraday]`). The Asian session is not added: on 4.2 years it lost (-36.6R over 239 trades).
- One position or pending order at a time (engine and bot).
- `entry_reason` (Thai) names the setup(s), the trend, and the RSI value.

## Parameters (`params.toml`)
Inherited: `min_gap_atr` 0.3, `impulse_body_atr` 1.0, `entry_fraction` 0.5, `sl_buffer_atr` 0.1, `rr` 2.0, `expiry_bars` 16, `atr_period` 14, `swing_window` 5, `ob_search_bars` 3, the H1 regime settings. New: `rsi_period` 14, `rsi_long_max` 70, `rsi_short_min` 30. Conventional values; not optimized.

## Pre-registered criteria (fixed before the run)
Standard criteria of `config/backtest.toml [criteria]` on the in-sample window of the 4.2-year M15 file (min 30 trades, PF >= 1.2, drawdown within `risk.toml`, >= 60% profitable slices, >= 60% positive parameter neighbours, random-baseline p <= 0.05, cost x2 PF >= 1.0, EURUSDm control reported) plus the side check (BUY and SELL each net positive). No relaxation, no rescue variant (different RSI limits, one setup only, long-only, other hours). Holdout stays unopened unless every in-sample criterion passes.

## Expected failure modes
- Both components had zero or negative gross edge on the long sample; a filter that removes trades cannot create gross edge unless it removes the losers, which is the hypothesis being tested.
- RSI is correlated with the impulse that creates the FVG: after a strong impulse RSI is often high, so the gate removes many long FVG setups (and the mirror for shorts).
- Union of setups: more trades, but the same costs per trade (~0.13R).

## What would falsify it
Any criterion above failing, or random entries with the same stops, targets and windows doing as well.

## Selection note (data-snooping)
Trial 16 on the same gold history (15 variants tried before it, none passed). The 2022-2024 part of the data was first seen on 2026-12-22, but both components were chosen after earlier looks at 2024-2026 data, so this is not a clean out-of-sample test. Demo trading of this strategy (user decision) is data collection only, not a claim of edge.

## Result (in-sample, XAUUSDm M15, 2022-09-27 to 2025-09-15; news calendar and random baseline applied; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 308 / 30.5% |
| Net R / per trade | **-64.1R / -0.208R** |
| Gross R / avg cost | -19.5R / 0.145R |
| Profit factor / at 2x costs | 0.713 / 0.451 |
| Max drawdown | 52.9% (limit 10%) |
| Profitable time slices | 20% (needs 60%) |
| Parameter variants positive | 0% (needs 60%) |
| Random baseline | **p = 0.563** (random mean -0.198R) |
| EURUSDm control PF | 0.753 |
| Side check | BUY -46.1R (195), SELL -17.9R (113): both negative |
| By setup | FVG 274 trades -47.2R; CHoCH+OB 29 trades -17.6R; both agreeing 5 trades +0.7R |

- **Failed** every criterion except the trade count. Its expectancy (-0.208R) equals that of random entries with the same stops, targets and costs (-0.198R): the signals add nothing over chance, and the loss is the cost of trading (about -0.15R per trade) plus a gross result below zero.
- The trend and RSI gates did not rescue either setup (FVG alone on the same data: PF 0.77, -0.16R per trade).
- No rescue variants. The demo run (config `[run].strategy = "smc_signal"`) is data collection at the user's request, with the backtest gate overridden as for `smc_fvg`; the risk manager's limits (10% drawdown stop, daily/weekly loss, consecutive losses) still apply, and the expected result is a loss of about 0.2R per trade.
