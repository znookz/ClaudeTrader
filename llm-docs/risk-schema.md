trigger: Read before sizing a trade, approving or vetoing a plan, changing limits, or writing code that opens orders (tools/risk, journal/risk_state.json, config/risk.toml).

# Risk schema

## Config: `config/risk.toml`
- `[account]` currency, `starting_balance`, `state_file`.
- `[limits]` `risk_per_trade_pct`, `max_daily_loss_pct`, `max_weekly_loss_pct`, `max_drawdown_pct`, `max_consecutive_losses`, `max_open_positions`, `max_total_risk_pct`, `max_spread_median_multiple`, `min_stop_spread_multiple`.
- `[sizing]` `slippage_buffer_spread_multiple`, `event_caution_risk_multiplier`, `high_volatility_risk_multiplier`, `max_notional_leverage`.
- `[spread]` lookback and timeframe for the median spread.
- Defaults are Claude's proposal for a demo start; the user confirms or edits. Nobody else loosens a limit.
- `max_drawdown_pct` and `risk_per_trade_pct` are also what the backtester uses (single source of truth).

## API (`tools.risk.manager`)
```python
evaluate(TradeRequest, AccountState, symbol_info: dict, cfg) -> Decision
```
- `TradeRequest`: symbol, side (1/-1), price, stop_distance, spread_points, median_spread_points, event_risk (clear|caution|block), volatility_regime (low|normal|high).
- `AccountState`: equity, peak_equity, day_start_equity, week_start_equity, open_positions, open_risk_money, consecutive_losses, halted.
- `Decision`: approved, lots, risk_money, risk_pct, rejections[], warnings[]. All applicable rejections are listed. Rejected = lots 0.
- State helpers: `initial_state`, `register_open(state, risk_money)`, `apply_closed_trade(state, pnl_money, released_risk_money)`, `start_new_day`, `start_new_week`, `save_state`, `load_state`.

## Veto rules (any one rejects)
halted flag; drawdown >= limit; daily or weekly loss >= limit; consecutive losses >= limit; open positions >= limit; spread > median x multiple; stop < spread x multiple; event_risk = block; min lot would exceed allowed risk; notional leverage too high; total open risk over limit.

## Bot contract
The bot must call `evaluate` before **every** order, use the returned `lots` unchanged, call `register_open` / `apply_closed_trade`, `start_new_day` / `start_new_week` at the boundaries (display timezone in `config/report.toml`), and persist state with `save_state`. A missing or rejected decision means no order.

## Files
- `journal/risk_state.json`: current AccountState, gitignored.
