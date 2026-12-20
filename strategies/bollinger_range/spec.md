# bollinger_range

Status: **untested** (no backtest yet). Do not trade or deploy until backtester signs off.

## Hypothesis
When gold has no D1 trend (ADX below the trend threshold), price oscillates around a short-term mean. An H4 close far outside its recent range is more likely to snap back toward the mean than to continue. This is the opposite regime to `donchian_trend`, which trades only when D1 is trending, so the two should not trade at the same time.

## Rules (decision at H4 bar close, fill at next H4 open)
- **Regime filter**: last *closed* D1 bar labeled `range` by `trend_series` (`config/analysis.toml`). D1 bars inside the indicator warm-up are not tradable (a warm-up bar is labeled `range` by default, so it must be excluded explicitly).
- **Long entry**: regime `range` and H4 close < lower Bollinger band (mean of `bb_window` H4 closes - `bb_std` x standard deviation). Short is the mirror (close above the upper band).
- **Initial stop**: `stop_atr_multiple` x ATR(H4, `atr_period`) from the fill. Emitted as `stop_distance`.
- **Exit**: H4 close back at or through the mean (long: close >= mean; short: close <= mean), or the D1 regime is no longer `range` (a trend has started; stop fighting it).
- No profit target beyond the mean. Sizing is not part of the strategy (risk-manager, from `stop_distance`).

## Parameters (`params.toml`)
`bb_window` 20, `bb_std` 2.0, `atr_period` 14, `stop_atr_multiple` 3.0. Conventional Bollinger settings; the stop is wider than donchian's because mean reversion needs room before the thesis is wrong. Not optimized.

## Expected failure modes
- A trend that starts inside a `range` label: repeated losses against the move until the D1 regime flips (the regime filter lags).
- Low win-size / high loss-size profile: many small wins, a few stop-outs that erase them. Win rate alone proves nothing; check expectancy and drawdown.
- Spread widens at extremes (news, thin liquidity), raising entry cost exactly when signals fire.
- Long positions pay negative swap on this broker (short swap is 0); long mean-reversion trades held several days carry that cost.

## What would falsify it
Same pre-set criteria as every strategy (`config/backtest.toml [criteria]`): enough trades, PF >= 1.2, drawdown inside the risk limit, profitable in most time slices, survives 2x costs, positive across parameter variations, holdout PF >= 1.0. Additionally: if almost all profit comes from one time slice, it is a regime accident, not an edge.

## Selection note (data-snooping)
Strategies evaluated on this gold history so far: `donchian_trend` (FAIL, in-sample). This is the second. Any further strategy on the same data raises the chance of a lucky pass; the count is part of the judgement.

## Known simplifications
No time stop, no trailing, no volatility-regime filter. Exit logic is stateless per bar; the backtester applies it only while a position is open.
