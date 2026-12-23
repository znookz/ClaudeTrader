trigger: changing, running or reading results of recovery_bot (demo-only bot that tries to win back losses with later trades)

# recovery_bot

**Shelved (user, 2026-12-23):** kept in the repo but not in the `run_bot.py` menu. Do not start it or add it back until the user asks.

Requested by the user (2026-12-23). NOT averaging: one normal trade at a time with SL and TP; a loss is remembered as `deficit` and LATER trades try to win it back. Demo only; the code refuses non-demo accounts. Daily profit cannot be guaranteed. The first version (averaging baskets, trial 31) was rejected by the user as a misreading and replaced; it is in git history (commit 3953393).

## Rules, trial 32 (fixed before the first run, 2026-12-23)
- Signal on a closed M15 bar: H1 close above EMA50 (closed H1 only), bar low <= M15 EMA20, close > EMA20 and close > open = buy; mirrored = sell.
- SL = 1.5 x ATR14(M15), TP = 1.5R. Entry at next open, Mon-Fri 07:00-19:00 UTC, spread <= 0.50, flat 20:45.
- One position; max 5 trades per day; no new trade once today's realized P/L >= `daily_goal_usd` (2).
- `deficit = max(0, deficit - trade P/L)`. Base lot 0.01, cap `max_lot` 0.50.

## Recovery methods (all fixed)
- `none`: always base lot.
- `full`: lot so that one TP pays deficit + goal.
- `split`: lot so that one TP pays deficit / 3 + goal.
- `wider`: base lot, TP moved out to pay deficit + goal, at most 4R.
- `strict`: like `split`, but while in deficit the H4 trend must agree too.

## Simulation
`python -m recovery_bot --backtest` (M15 bars, 4.2 years). Bid bars + bar spread + slippage each side, SL before TP inside a bar, margin ignored. Capital `capital`; equity <= 0 = blown, refilled and counted.

## Live
`python -m recovery_bot` (dry-run), `--send-orders` (demo). Magic 20261224. State `journal/recovery_bot/`; file `STOP` there blocks new trades. Tests `tests/recovery`.
