trigger: changing, running or reading results of signal_bot (demo bot that follows the CT_Signal indicator)

# signal_bot

Requested by the user (2026-12-28): one signal of `mql5/Indicators/CT_Signal.mq5` opens one order with the signal's SL and one target (`[orders] target = 3` = TP3, the price where the signal itself ends). Up to four signals of any side are open together, numbered #1 to #4 with the lowest free number, and handled separately (`[signal] max_open`, `InpMaxOpen` in the indicator, which draws at most 4); a new signal is skipped while all numbers are in use. Until 2026-12-28 20:15 Thai time a signal opened three orders (TP1, TP2, TP3) and only one BUY and one SELL could be open; rows with leg TP1/TP2 in `trades.csv` come from that version. Not a validated strategy (`llm-docs/lessons.md`, 2026-12-28). Demo only; refuses a real account.

- **Order sending needs** `[risk] approved_by_user = true` in `config/signal_bot.toml`: four open orders do not fit `config/risk.toml` (`max_open_positions = 1`), so the bot does not use the risk manager. The user approved it on 2026-12-28 for the limits then in the config; ask again before raising lot, number of orders or the daily limit.
- `engine.py` repeats the indicator's rule. Change both together. Everything is recomputed from the last 50,000 bars at each new bar, so a reconnect or restart cannot make it drift from the chart. The bot does not read the chart: inputs or timeframe changed on the chart must also be changed in the config.
- Entry: market orders within 20 s of the new bar, SL/TP at the price levels of the signal (same lines as on the chart). Skipped when: outside 00:00-20:30 UTC, spread > 0.50, price > 1.5 USD from the signal, `max_open` orders of this bot are already open, daily limit, early close, `STOP` file.
- Exit: SL/TP at the broker, all closed at 20:45 UTC, at the early close, or at the daily loss limit (2% of day-start balance, this bot's trades only; the risk of open orders and of the new one counts before entry). SL does not move after TP1.
- magic 20261228, comments `CTS:<signal number>:TP<target>`; position id = order ticket.
- Run: `python -m signal_bot` (dry-run, only logs `would_order`), `--send-orders`, `--replay`, `--report [demo|replay]`; also in `run_bot.py`.
- Runtime files in `journal/signal_bot/` (not committed): `trades.csv`, `replay_trades.csv`, `log.jsonl`, `state.json`.
- Tests: `tests/signal`.
