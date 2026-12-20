trigger: Read before producing or interpreting a daily briefing / trade plan, or before reading journal/briefings/.

# Briefing schema (`python -m tools.briefing.daily`)

Writes `journal/briefings/<date>_<symbol>.md` (Thai, for the user) and `.json` (below). Gitignored. Places no orders.

```json
{
  "generated_at_utc": "...", "symbol": "XAUUSDm", "strategy": "donchian_trend",
  "data": {"last_h4_bar_utc": "...", "age_hours": 38.5, "stale": true},
  "event_risk": null | {"event_risk": "clear|caution|block", "blocking": [], "upcoming": []},
  "macro": null | {"macro_bias": "bullish|neutral|bearish", "score": 0.0, "components": []},
  "macro_error": null | "reason",
  "technical": {"direction": {}, "signal": {}, "alignment": "", "volatility": {}, "levels": {}},
  "strategy_status": "UNTESTED | FAIL | IN_SAMPLE_PASSED_HOLDOUT_NOT_RUN | CRITERIA_MET",
  "signal": {"side": 1|-1|0, "exit_long": false, "exit_short": false, "stop_distance": 0.0},
  "account": {"equity": 0.0, "consecutive_losses": 0, "open_positions": 0},
  "plan": {"action": "NO_SIGNAL|BLOCKED|CANDIDATE", "blockers": [], "warnings": [],
           "side": 1, "entry_reason": "", "stop_distance": 0.0, "lots": 0.0, "risk_money": 0.0, "risk_pct": 0.0}
}
```
`event_risk` null = calendar file missing. `plan.side` and sizing fields exist only when a signal exists.

## Monitor mode
`python -m tools.briefing.daily` without `--strategy` builds the overview only: `strategy` null, `strategy_status` "NONE", `signal.side` 0, `plan.action` = `MONITOR` (never a candidate, no sizing). Warnings still apply (stale data, missing macro, calendar coverage). Freshness is judged on the D1/H4 data. Use it while no strategy has passed the backtest criteria.

## Decision rule (`tools/briefing/build.py`)
- No entry signal on the latest closed H4 bar => `NO_SIGNAL`.
- Signal present and **any** blocker => `BLOCKED`. Blockers: stale data (`config/briefing.toml`), strategy status not `CRITERIA_MET`, missing event calendar, any risk-manager rejection (`llm-docs/risk-schema.md`).
- Signal present, no blocker => `CANDIDATE`: a proposal awaiting the user's approval.
- Warnings (never block): missing macro, signal against macro bias, caution/high-volatility size reductions.
- Account figures come from `journal/risk_state.json` (or config start balance), not from the broker in real time.

## Rules
- A CANDIDATE is not an order. Orders go only through `tools.execution.bot --send-orders` after the user says yes.
- Add live headlines with the `news-scan` skill; they inform advice but do not change `plan.action`.
