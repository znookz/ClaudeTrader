trigger: Read before running, changing or auditing the execution bot (tools/execution), or before reading journal/bot_state.json, journal/bot_log.jsonl, journal/trades.csv.

# Execution schema

## Flow per step (`tools.execution.bot.run_step`)
0. Pending limit: if `pending_order` is set, ask the broker whether it is still waiting, filled (position id = order ticket, or already closed => deal history) or gone (expired/cancelled => `pending_gone`, no risk registered). A fill registers the open risk (`register_open`) and creates `open_trade`.
1. Reconcile: if the tracked position is gone from the account, read the deal history, append a row to `journal/trades.csv`, update the risk state (`apply_closed_trade`).
2. Sync equity from the broker (first run: peak = equity). Roll day/week references on date change (timezone: `config/report.toml`).
3. Fetch closed D1/H4 bars, run `strategy.generate_signals`, validate the contract. Skip if the latest closed H4 bar was already processed.
4. If a bot position is open: exit signal => close at market. Else if an entry signal fires: age check, halt file, unsupported columns (fail closed), event calendar (fail closed), broker min stop, `evaluate` (risk-manager), then the order. The order follows the signal columns like the backtest engine: `entry_type=limit` => pending limit at `entry_price` valid `entry_expiry_bars` bars after the signal bar closes (a new signal replaces the old pending order); `stop_price` (absolute) wins over `price -/+ stop_distance`; `take_profit_distance` is measured from the limit price (market: from the quote). Risk is sized on `|base - stop|`. A limit already at/through the market, a stop on the wrong side, `entry_type=stop` and `max_hold_bars` are NOT placed (logged as `blocked_*`).
4b. Session rules (`_enforce_session`, only `profile = "intraday"`, same `intraday_masks` as the backtest): at/after `flat_time_utc`, before `session_start_utc`, or within `news_flat_before_min` of a high-impact event, every bot position is closed (`exit_reason = flat`) and any pending order cancelled; inside the news block window pending orders are cancelled.
5. Persist `journal/bot_state.json` and the risk state.
Default is dry-run: decisions are logged, nothing is sent. `--send-orders` sends demo orders.

## Gates (`tools/execution/safety.py`)
`check_mode` (config + `.env` TRADING_MODE + real account type), `check_backtest_gate` (latest report with same `params_hash` must be `CRITERIA_MET`), `is_halted` (`journal/HALT`). Blocked => exit code 2.

## Files (all gitignored)
- `journal/bot_state.json`: `last_processed_bars{strategy: bar}`, `open_trade{strategy, position_id, side, risk_money, stop_distance, entry_spread_price, entry_reason, context, closing_by_signal, closing_reason, close_after}`, `pending_order{strategy, order_id, side, level, expiry, risk_money, stop_distance, entry_spread_price, entry_reason, context}`, `last_day`, `last_week`.
- `journal/risk_state.json`: AccountState (`llm-docs/risk-schema.md`).
- `journal/bot_log.jsonl`: one JSON per line, `time_utc`, `event`, details. Events: `bar_processed`, `risk_approved`, `risk_rejected` (with `rejections`), `dry_run_would_order`, `order_sent`, `limit_order_sent`, `limit_filled`, `pending_gone`, `pending_cancel_sent`, `flat_close_sent`, `fill_id_mismatch`, `close_sent`, `trade_closed`, `signal_stale`, `blocked_halt_file`, `blocked_no_event_calendar`, `blocked_stop_inside_broker_min`, `blocked_stop_wrong_side`, `blocked_limit_not_below_market`, `blocked_unsupported_signal`, `mt5_reconnected`, `mt5_reconnect_failed`, `signal_contract_error`, `closed_but_history_missing`, `step_error`.
- `journal/trades.csv`: schema in `llm-docs/journal-schema.md`, `source` = demo. `net_r` = realized money / risk money planned at entry (includes the slippage allowance, so it differs slightly from backtest price-R). `cost_r` is an estimate (entry spread / stop + swap + commission).

## Broker (`tools/execution/broker.py`)
`Broker` protocol; `MT5Broker` implements it. Exness demo notes: symbols carry an `m` suffix (`XAUUSDm`), server time is UTC. Fill modes are tried in `[orders].filling_modes` order. Order, close and deal-history code is unverified until the first `--send-orders` run on demo.

## Limits of this bot
One symbol, one position at a time. Market entries place SL relative to the quote, not the fill. A limit order can fill at the touch while the backtest needs `limit_penetration_spread_multiple` x spread of penetration, so live fills are slightly more frequent than simulated ones. Limit/cancel/TP code is verified only with the fake broker until a demo run. Polling every `poll_seconds`; if the PC sleeps, the server-side stop still protects open positions, entries are skipped when the signal is stale.

## Smoke test (`--smoke-test`, `tools/execution/smoke.py`)
`python -m tools.execution.bot --smoke-test`: demo only (same `check_mode`). Opens one long and closes it at once to prove orders reach the broker. Lots come from `evaluate` using `[smoke].stop_distance`; halt file, missing event calendar and risk rejection block it. Uses `[smoke].magic` (the strategy bot never sees it). Writes only `bot_log.jsonl` (`smoke_*` events); `trades.csv`, `risk_state.json`, `bot_state.json` are untouched. The backtest gate does not apply (not a strategy order). Exit: 0 ok, 2 blocked, 4 open/close failed (a failed close prints a warning; the position has a server-side stop).
