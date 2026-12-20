---
name: demo-bot-run
description: Run the execution bot on the MT5 demo account - dry-run first, then with orders once the strategy has passed backtest and risk-manager approves. Use when the user asks to start, check or stop the bot.
---

# demo-bot-run

```
.venv\Scripts\python.exe -m tools.execution.bot --once                 # one step, dry-run (no orders)
.venv\Scripts\python.exe -m tools.execution.bot                        # keeps polling, dry-run
.venv\Scripts\python.exe -m tools.execution.bot --send-orders          # sends demo orders
```
Schema, files and gates: `llm-docs/execution-schema.md`. Settings: `config/execution.toml`.

## Order of use
1. **Dry-run first.** Read `journal/bot_log.jsonl`: each processed H4 bar logs `bar_processed`; an entry signal logs `risk_approved` / `risk_rejected` and `dry_run_would_order` with the reason.
2. **`--send-orders` only when all hold** (the bot also enforces them):
   - `.env` has `TRADING_MODE=demo`, config mode is `demo`, and MT5 is logged in to a demo account;
   - the strategy's latest backtest with the same params hash is `CRITERIA_MET` (`require_backtest_pass`). If it is not, say so and do not edit the config to bypass it;
   - `data/events/events.json` exists (`event-calendar` skill), otherwise entries are blocked;
   - risk-manager has approved the deployment (`trade-approval`).
3. Report what happened from the log and `journal/trades.csv`; then use `daily-report` for the Thai summary.

## Stop
Create `journal/HALT` to block new entries at once (open positions keep their server-side stop). Ctrl+C stops the loop. Do not delete `HALT` after a risk halt without the user's say.

## Never
- Switch to live, edit `[live]`, or change `TRADING_MODE` to live. Only the user can, and it also needs a real account.
- Use `--send-orders` unprompted. If the user has not asked for orders, run dry-run.
- Place or close positions by hand outside the bot.
