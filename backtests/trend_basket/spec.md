# trend_basket: donchian_trend on USDJPY, EURUSD and EURAUD (trial 47)

Pre-registered 2026-12-25, before any run on USDJPY or EURAUD. Requested by the user. No bot is started, whatever the result.

## Question
Does the unchanged `donchian_trend` rule (D1 trend filter, H4 20-bar breakout, 10-bar exit, 2.5 ATR stop) make money after costs on a basket of three currency pairs?

The pairs were chosen for low spread relative to volatility, low correlation with each other and gold, and a minimum lot that fits 1,000 USD. No strategy result on USDJPY or EURAUD was seen before this file was committed.

## Already known (not new evidence)
- EURUSD in-sample was seen as the control of trial 1: 46 trades, -14.0R, PF 0.49. The basket therefore starts about 14R down, and USDJPY + EURAUD are the only new information. They are also reported on their own, but that is description, not a second chance to pass.
- Gold with the same rule: 57 trades, +0.09R per trade, p = 0.16, FAIL.

## Method
- Parameters unchanged (hash checked by the code). One hypothesis = one trial; the three pairs are pooled with equal weight per trade.
- In-sample: first bar to 2024-01-10 16:00 UTC (same boundary as trial 1). Later data is the holdout.
- Costs as in `config/backtest.toml`: bar spread, slippage 0.5x spread (1x on stops), swap. Two swap cases: `broker` = the values in `symbol_info.json`; `conservative` = 3% of price per year charged on both sides, because the broker's current swap is a snapshot (it changed several times this week) and is not valid for ten years.
- News blackout: only US events are in the calendar. ECB, BoJ and RBA are not covered.
- Random baseline: 500 runs per pair with the same count, side mix, stops and holding times; run k of each pair is pooled into run k of the basket.
- Each pair trades independently (up to three positions). `config/risk.toml` allows one position, so a pass would still need a separate user decision about limits.

## Criteria (all must hold, pooled, in-sample, `broker` swap unless stated)
1. At least 100 trades.
2. Profit factor >= 1.2.
3. Random baseline p <= 0.05.
4. At least 2 of the 3 pairs have a positive net R.
5. Costs x2: profit factor >= 1.0.
6. `conservative` swap: profit factor >= 1.0.
7. At least 60% of 5 equal time slices positive.
8. At least 60% of the parameter variants (+/-25%) have a positive mean R.
9. Drawdown at 1% risk per trade <= `max_drawdown_pct` in `config/risk.toml` (trades in order of exit).

## Decision (fixed)
- Any criterion fails -> **NOT SUPPORTED**. The holdout stays closed, no parameter is changed, no single pair is picked out of the basket.
- All hold -> the holdout is opened once: at least 30 trades, mean net R > 0 and PF >= 1.0 -> **SUPPORTED**, otherwise NOT SUPPORTED. Supported means "worth a paper test", not "profitable".
- Limit of the test: with about 150 trades and a spread of about 1.3R per trade the standard error is about 0.11R, so only an edge of about +0.3R per trade would be detected reliably. A fail does not prove the edge is zero.
