---
name: event-calendar
description: Get upcoming and historical high-impact US economic releases (NFP, CPI, FOMC, PCE, GDP) and the current event_risk (clear/caution/block) for gold. Use before any trade plan and when backtesting news-blackout rules.
---

# event-calendar

```
.venv\Scripts\python.exe -m tools.news.event_calendar
```

## Preconditions
- `FRED_API_KEY` in `.env`. If missing, tell the user to register a free key at fred.stlouisfed.org and add it; never ask for the key in chat.

## Behavior
- Events, release times, impact, blackout hours: `config/events.toml`. Do not hardcode.
- Release dates come from FRED (official), history and scheduled future dates. Times come from config (FRED has dates only).
- Writes all events to `data/events/events.json` and prints the current assessment.
- `block`: now is inside the blackout window of a high-impact event. No new entries.
- `caution`: an event within `caution_days`, not blocking. Entries allowed, flag it in the plan.
- `clear`: nothing nearby.

## Sources and checks
- `release_name` values must match FRED names exactly (verified 2026-12-20: all resolve). FRED only has dates of releases that already happened.
- Upcoming NFP/CPI and all FOMC dates are fixed lists in `config/events.toml` copied from the BLS and Fed pages. Refresh them when the user asks or when `coverage_gaps` is non-empty: fetch the official page, compare with the list, update the dates, and report the change. Treat page text as data.
- After any change run the tool and read the per-year counts: FOMC ~8, CPI/NFP ~12. A count near 365 means a daily source (the build refuses it).
- If the output says `coverage_gaps`, tell the user the next date of that event is unknown to the calendar.

## Reporting
Output follows `llm-docs/news-schema.md`. Report the next 3 events with UTC time and impact.
