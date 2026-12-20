# smc_choch_ob - Change of Character + Order Block retest (Smart Money Concepts, operationalized)

Status: **RETIRED (failed in-sample, 2026-12-20)**. Written and the pass/fail criteria fixed on 2026-12-20 **before** it was run. Holdout never opened. See "Result".

**Read this first.** Smart Money Concepts have no single canonical definition. This spec turns the usual words (CHoCH, order block) into numbers chosen by Claude. A result describes *these definitions*, not "SMC" in general. The definitions are not tuned afterwards.

## Hypothesis
After a pullback inside an H1 trend, the first M15 close that breaks the last counter-move swing (a change of character, CHoCH) shows the pullback is over. Price often returns to the last opposite-colored candle before the break (the order block, OB) before continuing. Entering at that retest gives a close, structure-based stop.

## Definitions (all computed on closed bars only)
- **Swing high/low**: M15 pivot with `swing_window` (5) bars on each side. A swing is known only `swing_window` bars after it forms.
- **Bearish structure**: the last two swing highs descend AND the last two swing lows descend. **Bullish structure** is the mirror.
- **Bullish CHoCH**: in bearish structure, an M15 bar **closes** above the last swing high. Fires once per swing high. **Bearish CHoCH**: in bullish structure, a close below the last swing low.
- **Order block (bullish)**: the last bearish candle (close < open) at or before the swing low that started the move, searched back at most `ob_search_bars` (3). Its full range is the zone. Bearish OB: the last bullish candle at or before the swing high.
- **HTF bias** (`htf_bias`): the signal must agree with the H1 regime (last closed H1 bar): bullish CHoCH only when H1 close > EMA50, EMA20 > EMA50 and EMA20 rising over 3 bars; bearish mirrored. Otherwise no trade.
- **Session**: the CHoCH bar closes between 07:00 and 19:00 UTC; everything flat at 20:45 UTC; news rules as in `config/backtest.toml [intraday]`.

## Rules (decision at the CHoCH bar close)
- **Entry**: limit at `entry_fraction` (0.5) of the OB range from its far edge (buy: high - 0.5 x range; sell: low + 0.5 x range), valid `expiry_bars` (16) M15 bars. Limit orders need to be traded through by 0.5 x spread to fill (engine rule).
- **Stop**: OB low (buy) or OB high (sell) beyond by `sl_buffer_atr` (0.1) x ATR(14). Skipped if the stop is on the wrong side.
- **Target**: `rr` (2.0) x planned risk from the limit price. No trailing.
- **Executability** as in risk-manager: skipped when the stop is wider than the minimum lot allows at 1,000 USD / 1% (9.84 USD) or narrower than 5 x spread; counted and reported.

## Parameters (`params.toml`)
`swing_window` 5, `ob_search_bars` 3, `entry_fraction` 0.5, `sl_buffer_atr` 0.1, `rr` 2.0, `expiry_bars` 16, `atr_period` 14, plus the H1 regime settings shared with `ema_pullback`. Conventional values; not optimized.

## Pre-registered criteria (fixed before the run)
- Standard criteria in `config/backtest.toml [criteria]`: >= 30 trades, PF >= 1.2, drawdown inside the risk limit, >= 60% profitable periods, PF >= 1.0 at 2x costs, >= 60% of parameter variants positive, **random-baseline p <= 0.05**, holdout PF >= 1.0.
- **Side check**: long and short each positive in-sample.
- **No relaxation and no variant**: if it fails, it is retired. Removing the HTF filter, changing the OB definition or any other tweak is a new trial with a new spec.
- Holdout stays unopened until the in-sample criteria pass.

## Result (in-sample, XAUUSDm M15, 2024-11 to 2026-03; news calendar applied; holdout untouched)
- **19 trades** (13 more signals skipped as too wide for the minimum lot): below the 30-trade minimum, so the random baseline was skipped and no statistic is reliable.
- Win rate 21%, PF 0.54, net -6.9R (-0.36R per trade), gross -5.2R, PF 0.46 at 2x costs, drawdown 10.4% (limit 10%), 1 of 5 time slices positive, 1 of 14 parameter variants positive, EURUSDm control PF 0.13. BUY -3.7R, SELL -3.2R.
- **Failed** on trade count, PF, drawdown, profitable slices, cost stress and parameter neighbours. Retired; no variant (loosening the structure rules or dropping the H1 bias would be a new trial).
- Why so few trades: of all CHoCH events, the H1-bias and session gates and the executability cap leave about 20 in 17 months. The definition (5-bar swings, two-sided structure, HTF alignment) is too selective to be testable at this sample size.

## Expected failure modes
- Structure labels flip constantly on noisy M15 bars; many CHoCH are noise.
- The limit entry fills most often when price keeps going through the zone (adverse selection) and misses the clean reversals.
- Tight OB-based stops are cheap to take but costs are large in R (see lessons: 0.06-0.12R per trade at this capital).
- Only ~2 years of M15 data, mostly an uptrend.

## What would falsify it
The criteria above. If random entries with the same stops, targets and windows do as well (baseline p high), the CHoCH/OB structure adds nothing.

## Selection note (data-snooping)
Setups tried on this gold history before this: `donchian_trend`, `bollinger_range`, `ema_pullback`, `ema_pullback_loose`, `orb_gold` (5 setups, 9 variants), all failed and none beat random entries. This and `smc_fvg` make 7 setups and 11 variants. Read any pass accordingly.

## Known simplifications
Bar-based fills (stop before target inside a bar). The execution bot does not yet support limit orders with take-profit, session close or news flat for this profile.
