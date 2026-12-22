trigger: changing, running or reading logs of handbook_bot

# handbook_bot

Independent of `tools/` and `bot/`. Rules: `docs/BOT-PROMPT-XAUUSD-Python-MT5.md`; interpretations: `handbook_bot/README.md`; results: `handbook_bot/SPEC.md`. Config: `config/handbook_bot.toml`. Magic 20261212 (existing bot: 20260101).

## Modules
- `detectors.py` D1-D10 on integer ticks; the sell side is the buy side on mirrored bars.
- `engine.py` setups, zones, levels, G5-G7, P3. `feed.py` bar order H4 > H1 > M15 > M5 (closed bars only).
- `risk.py` `decide()` = G2-G4, G8, lot, day rules. `paper.py` virtual fills (backtest and dry_run).
- `mt5_adapter.py` read-only MT5 and `order_check`. `mt5_orders.py` the only `order_send`; imported in demo mode only.
- `backtest.py` + `report.py`, `runner.py` (live), `news.py` (calendar CSV), `journal.py`, `data.py` (bar download).

Backtest and live use the same engine, `decide()` and feeder. Do not add a rule to only one path: `tests/handbook/test_runner.py` compares both.

## Runtime files (`journal/handbook_bot/`, not committed)
- `decisions.jsonl`: `event` = start | bar | signal | order_send | halt | gap | error | alert. `bar`: `t` (close, epoch UTC), `H4`/`H1`/`M15` trend, `zones[]`, `plans[]`, `events[]`. `signal`: `setup`, `dir`, `status` (OPENED | G4 | G8 | OTHER), `codes`.
- `state_<mode>.json`: `start_t` (replay start), `signals` (recorded outcomes by key), `p3`, `position`, `ledger`, `halt`, `account` (hash of server and login; the bot refuses to act on any other account, `AccountChanged`). A restart replays bars from `start_t` using the recorded outcomes. Changing rule parameters requires a new state file.
- `STOP` blocks new orders; `--clear-halt` clears a recorded anomaly.

## Checks after a change
Unit tests in `tests/handbook`; `python -m tests.handbook.oracle` (real data, independent rule implementation, must match fully). A parameter change is a new trial.
