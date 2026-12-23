trigger: changing, running or reading results of recovery_bot (demo-only loss-recovery / averaging bot)

# recovery_bot

Requested by the user (2026-12-23): profit every day, add to losing trades until at least break-even, blow-ups accepted (the user refills). Trial 31. Demo only; the code refuses non-demo accounts. Profit every day cannot be guaranteed: this is martingale/grid averaging (many small wins, rare total loss).

## Rules (fixed before the first run, 2026-12-23)
- One basket (one direction) at a time. New basket: Mon-Fri, `session` window UTC, spread <= `max_spread`, today's realized P/L < `daily_goal_usd`.
- Direction: last closed H1 close above EMA(`ema_period`) of closed H1 = buy, below = sell.
- Adverse move of `step_usd` from the last level (measured from the first entry) adds the next lot in `lots`.
- Close the whole basket when its floating P/L incl. swap >= target (`daily_goal_usd`).
- Basket stop: first entry -/+ `step_usd` * len(lots), sent to the broker as SL on every position.
- No flat time: baskets are held overnight and over weekends until target or stop.
- `carry`: after a losing basket, the deficit is remembered; while > 0 lots are multiplied by `recovery_scale` and target = goal + min(deficit, `recovery_chunk_usd`).

## Variants (all fixed; `config/recovery_bot.toml`)
- `double`: lots x2 per level, 8 levels, step 5.
- `mild`: lots ~x1.5, 8 levels, step 5.
- `flat`: 10 equal lots, step 8.
- `carry`: `mild` + recovery scale 2, chunk 20.

## Simulation
`python -m recovery_bot --backtest [M5|M15]`: bid bars + bar spread + slippage, long swap from symbol_info (triple Wednesday), margin ignored (optimistic), inside a bar the adverse extreme is processed first and a basket that added a level is not closed in that bar. Capital `capital`; equity <= 0 = blown, refilled with `capital` and counted.

## Live
`python -m recovery_bot` (dry-run), `--send-orders` (demo, hedging account). Magic 20261224. State `journal/recovery_bot/`; file `STOP` there blocks new baskets (open basket is still managed). Tests `tests/recovery`.
