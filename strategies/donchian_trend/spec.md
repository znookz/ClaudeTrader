# donchian_trend

Status: **untested** (no backtest yet). Do not trade or deploy until backtester signs off.

## Hypothesis
Gold trends persist for days to weeks. Trading only in the D1 trend direction and entering on H4 range breakouts captures continuation moves; counter-trend breakouts are mostly noise.

## Rules (decision at H4 bar close, fill at next H4 open)
- **Direction filter**: last *closed* D1 bar. `up` / `down` per `trend_series` (EMA 50/200 + ADX >= threshold, `config/analysis.toml`). `range` = no trades.
- **Long entry**: D1 trend `up` and H4 close > highest high of the previous `entry_window` H4 bars. Short is the mirror.
- **Initial stop**: `stop_atr_multiple` x ATR(H4, `atr_period`) from the fill price. Emitted as `stop_distance`.
- **Exit**: H4 close below the lowest low of the previous `exit_window` bars (long; mirror for short), or D1 trend turns against the position.
- No profit target: the edge, if any, comes from letting winners run.
- Sizing is not part of the strategy (risk-manager, from `stop_distance`).

## Parameters (`params.toml`)
`entry_window` 20, `exit_window` 10, `atr_period` 14, `stop_atr_multiple` 2.5. Chosen as conventional round values, not optimized.

## Expected failure modes
- Range/chop with a trending D1 label: repeated breakout failures, many small stop-outs.
- Headline spikes (CPI, FOMC, NFP) can gap through stops; backtester applies event blackout and slippage.
- Late entries after a move is mostly done.

## What would falsify it
Evaluate out-of-sample and on EURUSD as a control. Drop or rework if, after spread/swap/slippage: profit factor < 1.2, or max drawdown exceeds risk-manager's limit, or results depend on a narrow parameter band.

## Known simplifications
Fixed ATR stop only (no trailing). Exit logic is stateless (computed per bar); the backtester applies it only while a position is open.
