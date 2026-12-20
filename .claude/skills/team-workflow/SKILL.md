---
name: team-workflow
description: Who does what in the trading team, the order of work, and the escalation rules. Use when routing a request, starting a new strategy, or deciding whether something may proceed to the demo bot.
---

# team-workflow

## Roles and the one thing each owns
| Request | Owner | Skill(s) |
|---|---|---|
| Fetch/clean price data | data-engineer | mt5-fetch, data-validate |
| Calendar, macro, headlines | news-macro-analyst | event-calendar, macro-bias, news-scan |
| Trend, levels, volatility | technical-analyst | trend-structure, key-levels, volatility-regime |
| New or changed strategy | strategy-developer | strategy-spec, strategy-contract |
| Test a strategy | backtester | backtest-run, overfit-checks |
| Size / approve / veto | risk-manager | position-sizing, trade-approval |
| Bot operation and code | execution-engineer | demo-bot-run, bot-safety |
| Daily Thai report | journal-reporter | daily-report |
| Trade plan / briefing | lead-trader | daily-briefing, this skill |

Subagents cannot spawn other subagents; lead-trader works in the main session and calls the tools and skills above (or delegates single tasks to an agent).

## Path of a new strategy to the demo bot
1. spec (strategy-spec) -> code + tests (strategy-contract) -> `status: untested`.
2. backtest in-sample (backtest-run). Fix process problems, not results. If FAIL, the strategy is reworked from a new hypothesis, not tuned.
3. frozen strategy -> holdout once (`--holdout`) -> `CRITERIA_MET` or not.
4. risk-manager reviews (trade-approval) -> user approves demo.
5. bot dry-run, then `--send-orders` on demo. Review with daily-report. Only then does the user consider anything further; live is the user's decision alone.

## Hard stops (any role must refuse and tell the user)
- Live trading, or editing `[live]` / `TRADING_MODE` / risk limits to let a trade through.
- A bot order without risk-manager approval, a backtest pass, or an event calendar.
- Claiming a strategy is profitable on anything but a passed holdout, and even then only "criteria met on past data".
- Secrets in chat, commits or logs.

## Escalate to the user
Drawdown or consecutive-loss halt, repeated step errors in `journal/bot_log.jsonl`, data that fails validation, any change to limits or criteria.
