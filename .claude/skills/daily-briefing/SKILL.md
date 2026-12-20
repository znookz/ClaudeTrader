---
name: daily-briefing
description: Produce the daily trade plan for XAUUSD - refresh data, collect every role's view, and decide NO_SIGNAL / BLOCKED / CANDIDATE with reasons, in Thai. Use at the start of a trading day or whenever the user asks "should we trade now?".
---

# daily-briefing

Schema and rules: `llm-docs/briefing-schema.md`.

## Steps
1. **Data**: `.venv\Scripts\python.exe -m tools.data.update` (skill mt5-fetch). Stop and report if it errors.
2. **Calendar**: `.venv\Scripts\python.exe -m tools.news.event_calendar` (skill event-calendar). Needs `FRED_API_KEY`; if missing, say so, the plan will be BLOCKED on any signal.
3. **Briefing**: `.venv\Scripts\python.exe -m tools.briefing.daily` (add `--refresh-data` to do step 1 inside). **Without `--strategy` it runs in monitor mode** (no strategy, no signal, no sizing): market overview only. This is the default while no strategy has reached `CRITERIA_MET` (project status since 2026-12-20). Pass `--strategy <name>` only for a strategy that has passed. It runs technical view, strategy signal, backtest status, macro bias and the risk-manager decision. Output: `journal/briefings/<date>_<symbol>.md` and `.json`.
4. **News scan**: run the `news-scan` skill (web search) for the last 48h headlines the calendar cannot see (Fed speakers, geopolitics, central-bank buying). Add them under "ข่าวสด" in your answer, facts and interpretation separated. Material news that contradicts a CANDIDATE is a reason to recommend waiting; it does not change the tool's verdict.
5. **Answer in Thai**, conclusion first: the action (no trade / blocked / candidate), then reasons, then what the user must decide.

## Rules
- Never place orders. A CANDIDATE is a proposal; the user decides, and orders only go through `tools.execution.bot --send-orders` (skill demo-bot-run) after their explicit yes.
- Quote every blocker and warning from the briefing. Do not soften "strategy not backtested".
- If the briefing says BLOCKED because the strategy is not `CRITERIA_MET`, do not suggest editing criteria, parameters or `require_backtest_pass`.
- Say when inputs are missing (macro, calendar, stale data) instead of guessing them.
- The account figures come from the state file, not live; for live equity run the bot dry-run (`--once`).
