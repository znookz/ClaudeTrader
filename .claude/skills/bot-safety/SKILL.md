---
name: bot-safety
description: Review or change the execution bot code safely - gates, risk calls, journaling, testing with the fake broker. Use whenever bot code under tools/execution is edited or audited.
---

# bot-safety

## Invariants (tests pin each one; keep them)
1. No order path skips `tools.risk.manager.evaluate`; lots come from the decision unchanged.
2. `check_mode`: config mode, `.env` TRADING_MODE and the real account type must agree; demo config on a real account is blocked; live needs `[live].enabled`, env and a real account.
3. Backtest gate: orders only if the latest report for the same `params_hash` is `CRITERIA_MET`.
4. Fails closed: missing event calendar, contract violation, stale signal (older than `max_signal_age_minutes`), halt file, untracked open position => no entry.
5. Every bar is processed once (`last_processed_bar`); exits still run on stale bars.
6. Every closed trade is appended to `journal/trades.csv` (schema `llm-docs/journal-schema.md`) with its `entry_reason`; the risk state is updated from it.
7. First run takes equity from the broker, not from `starting_balance`.

## Changing the bot
- Depend on the `Broker` protocol only (`tools/execution/broker.py`). Extend `FakeBroker` in `tests/test_execution_tools.py` and add a test before touching `MT5Broker`.
- `MT5Broker` order/close/history code is verified only on a real demo account; after changing it, run `--once` dry-run for the read paths and ask the user before any `--send-orders` test.
- Run: `.venv\Scripts\python.exe -W error -m unittest discover -s tests -t .`
- Record mistakes in `llm-docs/lessons.md`.
