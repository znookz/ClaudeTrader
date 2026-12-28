trigger: changing, running or reading results of signal_bot (demo bot that follows the CT_Signal indicator)

# signal_bot

Requested by the user (2026-12-28): one signal of `mql5/Indicators/CT_Signal.mq5` opens three orders with the same SL and targets TP1, TP2, TP3. One BUY and one SELL signal can be open together and are handled separately (user, 2026-12-28; `[signal] two_sides`, `InpTwoSides` in the indicator); a repeat of a side that is still open is skipped. Not a validated strategy (`llm-docs/lessons.md`, 2026-12-28). Demo only; refuses a real account.

- **Order sending needs** `[risk] approved_by_user = true` in `config/signal_bot.toml`: three open orders do not fit `config/risk.toml` (`max_open_positions = 1`), so the bot does not use the risk manager. The user approved it on 2026-12-28 for the limits then in the config; ask again before raising lot, number of orders or the daily limit.
- `engine.py` repeats the indicator's rule. Change both together. Everything is recomputed from the last 50,000 bars at each new bar, so a reconnect or restart cannot make it drift from the chart. The bot does not read the chart: inputs or timeframe changed on the chart must also be changed in the config.
- Entry: market orders within 20 s of the new bar, SL/TP at the price levels of the signal (same lines as on the chart). Skipped when: outside 00:00-20:30 UTC, spread > 0.50, price > 1.5 USD from the signal, an order of an earlier signal on the same side is still open, daily limit, early close, `STOP` file.
- Exit: SL/TP at the broker, all closed at 20:45 UTC, at the early close, or at the daily loss limit (2% of day-start balance, this bot's trades only; the risk of open orders and of the new set counts before entry). SL does not move after TP1.
- magic 20261228, comments `CTS:<signal number 1 or 2>:TP1..3`; position id = order ticket.
- Run: `python -m signal_bot` (dry-run, only logs `would_order`), `--send-orders`, `--replay`, `--report [demo|replay]`; also in `run_bot.py`.
- Runtime files in `journal/signal_bot/` (not committed): `trades.csv`, `replay_trades.csv`, `log.jsonl`, `state.json`.
- Tests: `tests/signal`.
