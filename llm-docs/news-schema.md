trigger: Read before producing or consuming news-macro-analyst output, or before reading files under data/events/.

# News / macro schema

## event_risk (from `tools.news.event_calendar`)
```json
{
  "event_risk": "clear | caution | block",
  "as_of_utc": "ISO-8601",
  "blocking": [{"name": "CPI", "impact": "high", "time_utc": "ISO-8601"}],
  "upcoming": [{"name": "...", "impact": "...", "time_utc": "..."}]
}
```
- `block`: inside blackout window of a high-impact event. No new entries.
- `caution`: event within `caution_days`. Mention it in the plan.
- `clear`: no nearby event.

## macro_bias (from `tools.news.macro`)
```json
{
  "macro_bias": "bullish | neutral | bearish",
  "score": -1.0,
  "components": [{"series": "DFII10", "gold_signal": 1, "change": -0.2, "weight": 2, "last_date": "YYYY-MM-DD"}],
  "warnings": []
}
```
`score` in [-1, 1]. `gold_signal` is already signed for gold (+1 bullish).

## news_scan (from the news-scan skill, written by the agent)
```
facts: [{headline, source, date, fact}]
interpretation: [{view, implication_for_gold: bullish|neutral|bearish, confidence: low|med|high}]
material_news: true | false
```

## Files
- `data/events/events.json`: list of `{name, impact, time_utc}`, history + scheduled. Generated, gitignored. Backtester uses it for blackout rules.

## Rules
- All times UTC.
- Config: `config/events.toml`. Facts carry source and date; interpretation is labeled as such.
