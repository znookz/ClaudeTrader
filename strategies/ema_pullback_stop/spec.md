# ema_pullback_stop (and its siblings ema_pullback_market, ema_pullback_limit)

Status: **untested** (no backtest yet). Do not trade or deploy until backtester signs off.
Origin: rule set written by the user (H1 trend, M15 pullback, structure stop, 2R), with every vague term turned into a number below. Sizes and the entry-order comparison were delegated to Claude on 2026-12-20.

## Hypothesis
Intraday gold trends in the H1 direction for several hours at a time. A pullback to the M15 EMA zone that stops falling (reversal candle + RSI back through 50) is a lower-risk place to join the H1 trend than chasing a breakout, and a structure-based stop keeps the loss small relative to the 2R target. H1 with tangled EMAs is chop and is not traded.

## Common signal (decision at M15 bar close; same setup in all three variants — the 2R-room and stop-distance checks use each variant's own entry level, so a few signals differ)
- **H1 regime** (last *closed* H1 bar): up = close > EMA50 and EMA20 > EMA50 and EMA20 > EMA20 three bars ago. Down = mirror. Anything else = no trade. H1 warm-up (3 x 50 bars) is not tradable.
- **Pullback**: within the last 6 M15 bars the low (for buys) came within 0.25 x ATR(14) of the upper of EMA20/EMA50 (sells: the high within 0.25 x ATR of the lower of the two).
- **Trigger on the signal bar**: Bullish Engulfing (prior bar bearish; this bar bullish with its body covering the prior body) **or** Pin Bar (lower wick >= 2 x body and >= 60% of the bar range) **and** RSI(14) crossed up through 50 on this bar. Sells mirror it.
- **Session**: signal bar closes between 07:00 and 19:00 UTC. All positions are closed at 20:45 UTC. No new entry from 30 min before to 60 min after a high-impact event; open positions are closed 15 min before it (`config/backtest.toml [intraday]`).
- **Stop** = latest confirmed M15 swing low (3-bar pivot, at most 48 bars old) - 0.2 x ATR(14) (sells: swing high + 0.2 x ATR). No swing = no trade.
- **Target** = 2R from the planned entry. The setup is skipped if the nearest *major* opposite level is closer than 2R. Major level = M15 pivot with a 12-bar window (3 hours each side), last 200 bars. (The 3-bar pivot used for the stop is far too small to be a "major" level.)
- **Executability** (same rules as risk-manager): skipped when the stop is too wide for the minimum lot at the configured risk and capital, or narrower than 5 x spread. Counted and reported, not hidden.

## The one thing that differs: how the entry order is placed
| Variant | Order | Why it might be better | Why it might be worse |
|---|---|---|---|
| `ema_pullback_stop` | Buy stop at signal high + 0.05 x ATR (sell stop at signal low - 0.05 x ATR), valid 4 bars | Enters only if price confirms the reversal (the user's rule) | Pays the move first, worse price, whipsaw fills |
| `ema_pullback_market` | Market at the next M15 open | No missed trades, simplest | Enters without confirmation |
| `ema_pullback_limit` | Limit at 50% retrace of the signal candle, valid 4 bars | Better price, shorter stop, better R | Misses the strongest moves; adverse selection (fills when price keeps falling) |

## Pre-registered selection rule
Compared **in-sample only** on the same signals, with the same costs. A variant counts only if the standard criteria in `config/backtest.toml [criteria]` are met; among those that meet them, prefer the one that is more robust (cost-stress PF, share of profitable periods), not the one with the highest PF. If none meets them, none is used. The holdout is looked at once, for one frozen variant.

## Parameters (`params.toml`)
18 numeric parameters, all conventional round values, none optimized. More parameters = more room to overfit; the sensitivity test varies each by +/-25% (except `rsi_level`, `pivot_window`).

## Expected failure modes
- H1 trend that exhausts while M15 still prints "pullback" patterns (late entries).
- Stop distances above the executable limit are skipped, so trades cluster in low-volatility hours (a hidden volatility filter).
- Candlestick patterns add conditions without proven edge; if results are weak, test the version without them as a separate, counted trial.
- News: events inside the session are handled by blackout/flat rules, but unscheduled shocks are not.
- Only ~2 years of M15 history (since 2024-11), mostly a strong gold uptrend: short regime coverage.

## What would falsify it
The standard criteria; and additionally: if profit exists only in BUYs during the uptrend while SELLs lose, the strategy is just "long gold" in disguise; if the three variants disagree in sign, the edge is in order execution noise, not the setup.

## Revision log
- **v1 -> v2 (2026-12-20, before any statistically meaningful result)**: the first run produced only 2-4 trades per variant. A signal funnel showed the cause: the "2R room" check used 3-bar pivots as "major" resistance and rejected 95% of signals (212 of 222), and nothing enforced a minimum stop, so some stops were $0.04 wide (R and costs meaningless). Both were definition errors, fixed as above (12-bar pivots for major levels; stop >= 5 x spread as in risk-manager). v1 results were discarded; they had 2-4 trades and no statistical value. No other rule was changed.

## Result of the pre-registered comparison (in-sample only, XAUUSDm M15, 2024-11 to 2026-03; holdout untouched)
| Variant | Trades | PF | Gross R | PF at 2x costs | Skipped: stop too wide / too tight |
|---|---|---|---|---|---|
| stop | 11 | 1.01 | +0.80 | 0.87 | 9 / 1 |
| market | 18 | 0.90 | +0.50 | 0.74 | 7 / 0 |
| limit | 20 | 0.86 | -0.24 | 0.63 | 10 / 2 |

**Verdict: none passes, and the comparison cannot rank the entry methods.** With 11-20 trades, the standard error of the average result is roughly +/-0.3R, larger than any difference between variants. The rule set as written is too selective: of 222 candidate bars (H1 regime + pullback + RSI cross + candle + session) only ~40 survive the 2R-room check in 25 months. The EURUSDm control was worse (PF 0.2-0.65). Do not pick an entry order from this table.

## Selection note (data-snooping)
Strategies/variants evaluated on this gold history so far: `donchian_trend` (FAIL), `bollinger_range` (FAIL), and these 3 entry variants (one setup, three order types). Five trials in total; a pass must be read with that in mind.

## Known simplifications
Limit and stop fills are modeled on bar highs/lows (no tick data); within a bar, stop is assumed to trigger before the target. Fixed 2R target, no trailing or partial exits. The execution bot does not yet support stop/limit orders, take-profit, session close or news flat for this profile (market entries only after bot work).
