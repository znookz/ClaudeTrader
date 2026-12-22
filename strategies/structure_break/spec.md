# structure_break - sell when the uptrend's last support breaks, 1:1 (trial 23)

Status: **pre-registered, not run yet**.

## Source
Video sent by the user on 2026-12-22 (YouTube `HlaF0sgQlbo`, channel MJ OPO, published 2026-02-27; read from the auto-generated Thai transcript, the chart images were not analysed). The video is an educational clip that ends by selling a course. It shows hand-picked charts and gives no trade count, win rate or cost, so its claim of a higher win chance is untested.

## The method as described
Price rises to a high, pulls back and forms a support. While the support holds, expect more upside; when a candle closes below it, the trend has changed: sell. Stop at the wick of the previous candle, target 1:1, hold briefly. Any timeframe; examples on gold M15, M30, H1 and H4. The mirrored case is a buy.

## Rules (Claude's translation, closed bars only)
- **Structure**: M15 swing points with `swing_window` 3 bars each side, known 3 bars later. When a swing low is confirmed and it is above the previous swing low, and the swing high before it is above the one before that, that low is "the support" of an uptrend. It is watched until it breaks or a newer swing low replaces it (a weak bounce with a lower high does not cancel it; that is the case the video shows). Downtrend mirrored.
- **Entry**: first M15 close below the support -> sell at the next open (buy mirrored). Each level fires once.
- **Stop**: beyond the more distant wick of the break bar and the bar before it, plus 0.1 x ATR(14). Stops tighter than 5 x spread are skipped (risk rule).
- **Target**: 1.0 x risk.
- **Session**: entries 00:00-19:00 UTC, flat 20:45, shared news rules.

Left out because the video leaves them to judgement: skipping when the support candle is "too small", trading the break of a sideways range, and checking for a nearby level before the target.

## Difference from earlier trials
`smc_choch_ob` used a similar event but dropped the setup after a lower high, required the H1 trend to agree and waited for a pullback to an order block (19 trades). This one enters at once, against the old trend, with 1:1.

## Parameters
`swing_window` 3, `atr_period` 14, `sl_buffer_atr` 0.1, `rr` 1.0. Not optimized.

## Pre-registered criteria
Standard criteria of `config/backtest.toml [criteria]` on the 4.2-year M15 in-sample window, EURUSDm control reported, plus the side check (BUY and SELL each net positive). At 1:1 the win rate must exceed 50% plus costs. No rescue variant; holdout stays closed unless all pass.

## Expected failure modes
Breaks of obvious swing lows are often false breaks (swing_break, trial 18, lost by following breaks); a stop of one or two candles makes the cost share large.

## Selection note
Trial 23 on the same gold history (22 variants tried, none passed).
