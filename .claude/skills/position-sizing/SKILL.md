---
name: position-sizing
description: Compute lot size and risk money for a proposed XAUUSD/EURUSD entry from its stop distance, with spread allowance and cautious-condition multipliers. Use for every trade plan before an order is considered.
---

# position-sizing

```
.venv\Scripts\python.exe -m tools.risk.check --symbol XAUUSD --side long --price 2035 --stop-distance 18.5 --spread-points 25 --event-risk clear --volatility-regime normal
```
Exit code 0 = approved, 1 = rejected. Output JSON: `decision` (lots, risk_money, risk_pct, rejections, warnings) and the `state` used. Fields: `llm-docs/risk-schema.md`.

## Formula
- Target risk = equity x `risk_per_trade_pct` x multipliers (event caution, high volatility).
- Loss per lot at the stop = (stop_distance + spread x slippage buffer) / tick_size x tick_value.
- Lots = target risk / loss per lot, **rounded down** to `volume_step`. Never rounded up: if even the minimum lot risks more than allowed, the trade is rejected.

## Inputs
- `stop_distance`: from the strategy signal (`stop_distance`). `price`, `spread-points`: current market. Median spread comes from stored bars unless `--median-spread-points` is given.
- `event_risk`: from news-macro-analyst. `volatility-regime`: from technical-analyst.
- Account state: `journal/risk_state.json` (written by the bot); if absent, starting balance from `config/risk.toml` is used and the report says so.
- Needs `data/<SYMBOL>/symbol_info.json` (mt5-fetch).

## Rules
- Do not change `config/risk.toml` to make a trade pass. Limits change only on the user's instruction.
- Report lots, money at risk, % of equity, and every warning. Sizing is never an entry recommendation.
