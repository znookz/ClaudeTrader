# m5_squeeze_burst - M5 volatility squeeze breakout scalp (trial 13)

Status: **RETIRED (failed in-sample, 2026-12-22)**. Spec written 2026-12-21 before any run; holdout never opened. Definitions are Claude's; not tuned afterwards.

## Hypothesis
After a few quiet M5 bars (compression), a bar with a large body that closes near its extreme signals the start of an expansion that continues for a short time. Momentum continuation over ~30 minutes, different from `orb_gold` (fixed opening range) and `donchian_trend` (D1).

## Definitions (closed M5 bars)
- **Squeeze**: the mean true range of the last `squeeze_bars` (6) bars before the signal bar <= `squeeze_atr` (0.7) x ATR(`atr_period` 48) (the 4-hour baseline) as of the bar *before* the signal bar, so the burst does not inflate its own baseline.
- **Burst bar**: body >= `burst_body_atr` (1.2) x ATR(48), close within the top (long) or bottom (short) 25% of the bar's range (`close_extreme` 0.75), and close beyond the squeeze bars' high (long) or low (short).
- **Session**: signal bar closes 07:30-19:00 UTC; flat at 20:45; news rules from `[intraday]`.

## Rules (decision at the close of the burst bar)
- **Entry**: market at the next M5 open (chasing; costs include the gap).
- **Stop**: the burst bar's far extreme (long: low; short: high) minus/plus 0.1 x ATR(48); skipped if the stop is wider than `max_stop_atr` (2.0) x ATR(48).
- **Target**: `rr` (1.2) x risk.
- **Time stop**: close at the open of bar `max_hold_bars` (6) after entry.
- One position at a time (engine); no new signal within `cooldown_bars` (6) bars of the previous signal.

## Parameters (`params.toml`)
`squeeze_bars` 6, `squeeze_atr` 0.7, `burst_body_atr` 1.2, `atr_period` 48, `rr` 1.2, `max_stop_atr` 2.0, `max_hold_bars` 6, `cooldown_bars` 6. Conventional values; not optimized.

## Expected failure modes
- False breakouts reverse right after entry; entering at the next open after a big bar pays most of the move's spread and slippage.
- News bursts are blocked by the calendar, but unscheduled news is not.
- Few signals if the squeeze condition is strict; report the filter funnel before reading P/L (lessons: funnel before judging).

## What would falsify it
The criteria below, or random entries with the same stops, targets and hold doing as well.

## Revision log (before any run)
- 2026-12-21 (code written, not run): ATR(48) is lagged one bar (baseline excludes the burst bar); cooldown counted from the previous signal; the stop buffer is `stop_buffer_atr` 0.1; added parameters `close_extreme` 0.75 and `stop_buffer_atr` 0.1 to the list. Funnel counts (squeezed / burst / accepted) are reported with the result.

## Pre-registered criteria (fixed before any run)
Standard criteria of `config/backtest.toml [criteria]` (>= 30 trades, PF >= 1.2, drawdown within `risk.toml`, >= 60% profitable slices, >= 60% positive parameter neighbours, random-baseline p <= 0.05, cost x2 PF >= 1.0, news blackout applied). Plus: BUY and SELL must each be net positive (side check), and average cost must be below half of gross R per trade. No relaxation, no rescue variant (long-only, session-half, etc.). Holdout stays unopened until the in-sample criteria pass. Executability is counted and reported (stop >= 5 x spread; max stop for the minimum lot at the account size).

## Selection note
Trial 13 of the multiple-testing tally (11 earlier variants all retired, see `llm-docs/lessons.md`). With 14 variants a single p < 0.05 is expected by chance about 0.7 times; read p together with the side check and cost stress, not alone. Planned comparison account: GoldTest02 (10,000 USD demo) against GoldTest01 running smc_fvg.

## Result (in-sample, XAUUSDm M5, 2026-04-10 to 2026-10-06; only ~8 months of M5 exist in MT5, so the in-sample is ~4 months; news calendar applied; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 19 / 42.1% |
| Net R / per trade | -2.8R / -0.146R |
| Gross R / avg cost per trade | -1.6R / 0.060R |
| Profit factor / at 2x costs | 0.600 / 0.403 |
| Max drawdown | 3.4% |
| Random baseline | not computed (< 20 trades) |
| EURUSDm control PF | - |

- **Failed** the pre-registered criteria (PF < 1.2, profitable slices, cost stress, parameter neighbours; see the report in `backtests/m5_squeeze_burst/`). Retired; no variant, no rescue.
- Gross R is already negative before costs, so costs are not the whole story. Trades per day in-sample: about 0.3 (63 trading days assumed), i.e. not clearly more frequent than `smc_fvg` (~0.6 per day).
- The sample is short (about 4 months): the verdict is "no support", not "proven useless".
