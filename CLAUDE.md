# ClaudeTrader

Multi-agent trading team. Workspace for data, strategies, backtests and the execution bot.

## Scope (current)
- Market: gold (primary), EURUSD (control instrument). USDJPY and EURAUD: research data only (trial 47 failed, no bot). Forex/CFD via MT5. Broker symbols are `XAUUSDm` / `EURUSDm` (Exness demo, server time UTC); skills say XAUUSD for the instrument, config uses the broker names.
- Style: Day trading (user decision 2026-12-20): H1 = direction, M15 = signal, flat by 20:45 UTC. Swing (D1/H4) was tested first and is still supported by the tools. Twenty-eight strategy variants have been tested on the gold history; none is supported; trial 25 `structure_break_open` is inconclusive although the tool reports `CRITERIA_MET` (see `llm-docs/lessons.md`).
- Language: Python.
- Mode: demo / paper only. Live trading requires an explicit user instruction in chat.
- **Status (2026-12-26): strategy search paused by the user** (67 variants tried, none supported). Focus: measuring the user's own demo trades with `tools/manual_journal` (`llm-docs/manual-journal-schema.md`). Do not propose or run new trials unless the user asks; then only with a new hypothesis or longer data and a pre-registered spec (each new try counts toward the multiple-testing tally in `llm-docs/lessons.md`). Use the daily briefing without `--strategy`. The pause does not cover the demo bots: start or stop them only when the user asks.

## Team
Agent definitions live in `.claude/agents/`. Skills live in `.claude/skills/`.

| Agent | Role |
|---|---|
| lead-trader | Routes tasks, merges team views into a trade plan |
| data-engineer | Fetches, cleans, stores price data |
| technical-analyst | Price action, trend, support/resistance |
| news-macro-analyst | News, economic calendar, macro drivers of gold |
| strategy-developer | Designs and codes strategies |
| backtester | Tests with spread/swap/slippage; checks overfit and look-ahead bias |
| risk-manager | Position sizing, drawdown limits; has veto |
| execution-engineer | Builds and runs the order bot |
| journal-reporter | Daily report (Thai): trades opened, P/L, reason for each entry |

## Hard Rules
- The bot never sends an order without a risk-manager approval (`tools.risk.manager.evaluate`). Limits are in `config/risk.toml`; only the user changes them. Exception approved by the user (2026-12-22): `handbook_bot/` uses only the risk rules of the handbook (`config/handbook_bot.toml`).
- Default execution mode is paper/demo. Never switch to live on your own.
- No hardcoded limits, symbols or timeframes in code; read them from `config/`.
- Exception requested by the user (2026-12-23): `lab_bot/` (experimental, demo only) uses only its own limits in `config/lab_bot.toml` (fixed 0.01 lot, 10% daily loss). See `llm-docs/lab-bot-schema.md`.
- Exception requested by the user (2026-12-23): `recovery_bot/` (demo only, later trades size up to win back losses, user accepts blow-ups) uses only `config/recovery_bot.toml`; no risk-manager approval. It must never run on a real account. See `llm-docs/recovery-bot-schema.md`.
- Exception approved by the user (2026-12-28): `signal_bot/` (demo only, three 0.01-lot orders per CT_Signal signal, at most one BUY and one SELL signal open = 6 orders) uses only its own limits in `config/signal_bot.toml` (2% daily loss); no risk-manager approval. See `llm-docs/signal-bot-schema.md`.
- Secrets (API keys, account numbers) live only in `.env`. Never print or commit them.
- No new dependencies without user instruction.
- Backtest results are invalid unless spread, swap and slippage are modeled.

## Workflow
Routing, the path from strategy idea to demo bot, and hard stops: skill `team-workflow`. Daily plan: skill `daily-briefing`.

## Lessons
- Read `llm-docs/lessons.md` before coding. When a mistake is found and fixed, append an entry (Problem -> Cause -> Handling).

## Layout
- `data/` price and calendar data (`data/raw/` is not committed)
- `strategies/` strategy code and specs
- `backtests/` backtest code and reports
- `bot/` execution bot
- `handbook_bot/` separate bot for the handbook rules (dry_run/demo only; see `llm-docs/handbook-bot-schema.md`)
- `recovery_bot/` experimental loss-recovery bot (one trade at a time) (demo only; see `llm-docs/recovery-bot-schema.md`)
- `signal_bot/` follows the CT_Signal indicator, three orders per signal (demo only; see `llm-docs/signal-bot-schema.md`)
- `tools/manual_journal/` read-only journal of the user's own MT5 trades, with risk alerts (see `llm-docs/manual-journal-schema.md`)
- `journal/` trade logs and reviews
- `config/` risk limits, symbols, timeframes
- `llm-docs/` LLM-facing reference (English, must start with a `trigger:` line)
- `docs/` human-facing docs (Japanese)
