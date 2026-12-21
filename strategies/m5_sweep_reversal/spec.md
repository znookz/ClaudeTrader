# m5_sweep_reversal - liquidity sweep reversal at the London open (trial 14)

Status: **RETIRED (failed in-sample, 2026-12-22)**. Spec written 2026-12-21 before any run; holdout never opened. Definitions are Claude's; not tuned afterwards.

## Hypothesis
Price often runs through the high or low of the Asian session at the London open, takes the resting orders, and closes back inside the range. Trading the failed breakout back into the range gives a close structural stop. This is the only one of the three that is a pattern-based (SMC-like) idea, so each definition is fixed here.

## Definitions (closed M5 bars, UTC)
- **Asian range**: high and low of 00:00-06:59 UTC of the same day (needs >= 80% of the bars; the range must be >= `min_range_atr` (1.5) x ATR(`atr_period` 48), else no trade that day).
- **Sweep**: between 07:00 and 10:00 UTC, an M5 bar's high exceeds the Asian high (or low below the Asian low) by at least `sweep_min_atr` (0.1) x ATR(48).
- **Reclaim**: within `reclaim_bars` (3) bars of the sweep bar (inclusive), a bar closes back inside the range. The signal is that close.
- Only the first valid sweep per side per day; at most one trade per day (the first signal).

## Rules (decision at the close of the reclaim bar)
- **Entry**: market at the next M5 open.
- **Stop**: beyond the sweep extreme by 0.1 x ATR(48); skipped if wider than `max_stop_atr` (2.5) x ATR(48).
- **Target**: `rr` (1.5) x risk, but not beyond the opposite side of the Asian range.
- **Time stop**: close at the open of bar `max_hold_bars` (8) after entry; flat at 20:45; news rules from `[intraday]`.

## Parameters (`params.toml`)
`min_range_atr` 1.5, `sweep_min_atr` 0.1, `reclaim_bars` 3, `atr_period` 48, `stop_buffer_atr` 0.1, `rr` 1.5, `max_stop_atr` 2.5, `max_hold_bars` 8, `sweep_start_utc` 07:00, `sweep_end_utc` 10:00. Conventional values; not optimized.

## Expected failure modes
- At most one trade per day, so about 250 trades per year: the 200-trade reading threshold takes close to a year of history (the sample may stay inconclusive; say so rather than loosen the rule).
- A real breakout (not a sweep) runs the stop; London-open news is blocked only when scheduled.
- Asian range definition depends on the broker server clock (UTC, checked).

## What would falsify it
The criteria below, or random entries (same time window, stops, targets, hold) doing as well.

## Revision log (before any run)
- 2026-12-21 (code written, not run): ATR(48) is read at the last Asian bar and held fixed for the day (all thresholds that day use it). A sweep that is not reclaimed within `reclaim_bars` is dead for that side for the day. If the first signal of the day fails the stop-width or target check, the day is skipped (no second try). Funnel counts are reported with the result.

## Pre-registered criteria (fixed before any run)
Standard criteria of `config/backtest.toml [criteria]` (>= 30 trades, PF >= 1.2, drawdown within `risk.toml`, >= 60% profitable slices, >= 60% positive parameter neighbours, random-baseline p <= 0.05, cost x2 PF >= 1.0, news blackout applied). Plus: BUY and SELL must each be net positive (side check), and average cost must be below half of gross R per trade. No relaxation, no rescue variant (long-only, session-half, etc.). Holdout stays unopened until the in-sample criteria pass. Executability is counted and reported (stop >= 5 x spread; max stop for the minimum lot at the account size).

## Selection note
Trial 14 of the multiple-testing tally (11 earlier variants all retired, see `llm-docs/lessons.md`). With 14 variants a single p < 0.05 is expected by chance about 0.7 times; read p together with the side check and cost stress, not alone. Planned comparison account: GoldTest02 (10,000 USD demo) against GoldTest01 running smc_fvg.

## Result (in-sample, XAUUSDm M5, 2026-04-10 to 2026-10-06; only ~8 months of M5 exist in MT5, so the in-sample is ~4 months; news calendar applied; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 59 / 39.0% |
| Net R / per trade | -10.2R / -0.173R |
| Gross R / avg cost per trade | -3.6R / 0.113R |
| Profit factor / at 2x costs | 0.702 / 0.393 |
| Max drawdown | 11.45% (limit 10%) |
| Random baseline | p = 0.629 (random mean -0.122R) |
| EURUSDm control PF | - |

- **Failed** the pre-registered criteria (PF < 1.2, profitable slices, cost stress, parameter neighbours; see the report in `backtests/m5_sweep_reversal/`). Retired; no variant, no rescue.
- Gross R is already negative before costs, so costs are not the whole story. Trades per day in-sample: about 0.9 (63 trading days assumed), i.e. not clearly more frequent than `smc_fvg` (~0.6 per day).
- The sample is short (about 4 months): the verdict is "no support", not "proven useless".
