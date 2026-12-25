trigger: changing, running or reading results of tools/manual_journal (read-only journal of the user's own MT5 trades)

# manual_journal

Requested by the user (2026-12-25). Records trades the user opens by hand and warns when risk exceeds a limit. It must stay read-only: no order-sending or order-checking calls (a test greps the source, and the fake MT5 has no such functions).

- Run: `python -m tools.manual_journal` (once), `--watch` (poll, record, console + popup alerts), or option 7 of `run_bot.py`. Does not start MT5 by itself.
- Config `config/manual_journal.toml`. Limits come from `config/risk.toml` (`risk_per_trade_pct`, `max_total_risk_pct`); an optional `[limits]` table overrides them for manual trades only. Only the user changes limits.
- Manual trade = opening deal has magic 0. A bot trade closed by hand is still a bot trade.
- Initial SL: SL in the opening order (`sl_source=order`), else the first SL `--watch` saw (`watch`), else unknown: no risk % and no R. MT5 history does not keep an SL that was set after opening, and the user usually sets it that way, so R needs `--watch` running while they trade.
- risk_pct = loss at the initial SL / balance just before entry (current balance minus all later deals). R = net result (profit + commission + swap + fee) / that loss. total_risk_pct = manual trades open at that entry, initial SLs, unknown ones left out.
- Alerts use the current SL and current balance: over the per-trade limit, over the total limit (2+ positions), no SL after `no_sl_grace_seconds`. Repeated only when risk grows by `repeat_when_risk_grows`.
- Files in `journal/manual/` (not committed): `trades.csv` (upsert by account hash + position id, so rows survive a demo reset), `summary.md`, `state.json` (first SL seen). Not the same columns as `journal-schema.md`.
- Tests: `tests/test_manual_journal.py`.
