trigger: changing, running or reading results of tools/manual_journal (read-only journal of the user's own MT5 trades)

# manual_journal

Requested by the user (2026-12-25). Records trades the user opens by hand and warns when risk exceeds a limit. It must stay read-only: no order-sending or order-checking calls (a test greps the source, and the fake MT5 has no such functions).

- Run: `python -m tools.manual_journal` (once), `--watch` (poll, record, console + popup alerts, ask the entry reason), `--notes` (ask for recent trades without a reason), or option 7 of `run_bot.py`. Does not start MT5 by itself.
- Config `config/manual_journal.toml`. Limits come from `config/risk.toml` (`risk_per_trade_pct`, `max_total_risk_pct`); an optional `[limits]` table overrides them for manual trades only. Only the user changes limits.
- Manual trade = opening deal has magic 0. A bot trade closed by hand is still a bot trade.
- Initial SL: SL in the opening order (`sl_source=order`), else the first SL `--watch` saw (`watch`), else unknown: no risk % and no R. MT5 history does not keep an SL that was set after opening, and the user usually sets it that way, so R needs `--watch` running while they trade.
- risk_pct = loss at the initial SL / balance just before entry (current balance minus all later deals). R = net result (profit + commission + swap + fee) / that loss. total_risk_pct = manual trades open at that entry, initial SLs, unknown ones left out.
- Alerts use the current SL and current balance: over the per-trade limit, over the total limit (2+ positions), no SL after `no_sl_grace_seconds`. Repeated only when risk grows by `repeat_when_risk_grows`.
- Entry reasons (2026-12-25): `[notes]` in the config lists the setups. For each new open trade `--watch` starts `note_window.py` as a separate process, one at a time, so an open window never delays an alert; it returns the keyboard focus to the previous window. Skip is stored and not asked again.
- The per-setup table counts only closed trades whose reason was saved while the trade was open (`note_timing`); a reason written after the result is known is biased, so it is kept in the CSV but left out. Do not relax this. Groups under `min_trades_per_setup` are marked; the best-looking setup is a lead, not evidence (multiple comparisons).
- The per-symbol table (2026-12-26) counts every closed trade, with or without a reason: the symbol is known at entry, so there is no hindsight bias. Trades without a known SL count in USD but not in R. It shares `_group_table` and `min_trades_per_setup` with the per-setup table.
- Files in `journal/manual/` (not committed): `trades.csv` (upsert by account hash + position id, so rows survive a demo reset), `summary.md`, `state.json` (first SL seen), `notes.json` (reasons; both processes re-read it before writing). Not the same columns as `journal-schema.md`.
- Tests: `tests/test_manual_journal.py`.
