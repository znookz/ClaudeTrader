trigger: changing, running or reading results of lab_bot (experimental M1 demo bot)

# lab_bot

Experiment requested by the user (2026-12-23) to collect lessons, not a validated strategy. Demo only. Independent of `bot/`, `tools/execution` strategies and `handbook_bot/` (reuses `tools.execution.broker.MT5Broker`, pivots and zone detection).

- Config `config/lab_bot.toml`; magic 20261223; comment `LAB:<setup>:<level>`.
- Own risk rules (not `config/risk.toml`): fixed lot, daily loss limit 10% of day-start balance for this bot's trades (open risk counted), max 3 positions, flat 20:45 UTC. No news filter, no trend filter (M15 trend is only a tag).
- `engine.py` signals (M15 swing/FVG/supply-demand, H1 key levels, M1 bounce/break), `book.py` risk gate + virtual fills, `__main__.py` replay / dry-run / demo, `report.py` grouped results.
- Run: `python -m lab_bot` (dry-run), `--send-orders` (demo), `--replay`, `--report [demo|dry|replay]`.
- Runtime files in `journal/lab_bot/` (not committed): `trades.csv`, `dry_trades.csv`, `replay_trades.csv`, `log.jsonl`, `state.json`; create `STOP` to block new entries.
- Tests: `tests/lab`. A rule change counts as a new trial (`llm-docs/lessons.md`).
