---
name: trade-approval
description: Approve or veto a trade plan or a bot deployment against the risk limits, and state every reason. Use whenever lead-trader proposes an entry or execution-engineer asks to start the bot.
---

# trade-approval

The veto is final. No other agent may override it; only the user can change limits or resume after a halt.

## Trade plan
1. Run `position-sizing` for the plan. If it exits 1, the answer is **VETO** with every rejection reason, verbatim.
2. If approved, answer **APPROVED** with lots, risk money, risk %, warnings, and the state used (equity, drawdown, day/week loss, consecutive losses).
3. A trade plan must carry: symbol, side, price, `stop_distance`, strategy name, event_risk, volatility regime. Missing field = **VETO** ("incomplete plan").

## Bot deployment (paper or live)
Approve only if all hold; otherwise VETO and list what is missing:
- the strategy's latest backtest verdict is `CRITERIA_MET` (holdout run), report and params hash cited;
- mode is demo/paper. **Live trading requires the user's explicit instruction in chat**; never approve it on your own;
- the bot calls `tools.risk.manager.evaluate` before every order and writes `journal/risk_state.json` and `journal/trades.csv`;
- credentials come from `.env`, no hardcoded limits.

## Halts
Drawdown limit and consecutive-loss limit stop all new entries until the user reviews. Say so plainly, summarize the losing trades (use the daily-report), and do not suggest loosening limits.
