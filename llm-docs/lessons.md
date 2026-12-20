trigger: Read at the start of any coding task in this repo, and before running tests or installing anything. Append a new entry whenever a mistake is found and fixed.

# Lessons learned

Format: **Problem** -> **Cause** -> **Handling**.

## Environment (Windows)
- `pip` not on PATH -> only `python` is -> use `.venv\Scripts\python.exe -m pip` and `-m unittest`.
- PowerShell shows `NativeCommandError` after `unittest` runs because unittest writes to stderr -> not a failure; check for the `OK` / `FAILED` line.
- `zoneinfo` needs the `tzdata` package on Windows -> it is installed transitively by pandas; do not remove pandas without checking.
- Git warns "LF will be replaced by CRLF" on every commit -> harmless; consider a `.gitattributes` if it becomes noise.

## Libraries
- pandas 3.x: `Series.dt.weekday` is deprecated -> use `dt.day_of_week`. Run tests with `-W error` so deprecations fail early.
- Module named `calendar.py` would shadow the stdlib -> name modules `event_calendar.py`, avoid stdlib names (`calendar`, `time`, `json`, `types`).
- MT5 Python package returns `time` as server-clock epoch labeled as UTC -> must be re-interpreted in the broker timezone, then converted (see `tools/data/timeutil.py`).

## Process
- Unverified external facts (FRED release names, `release/dates` behavior, MT5 symbol names) -> do not guess in config; code resolves by exact match and fails with close matches. Verify on the first live run and record the result here.
- Config format drift: `config/risk.yaml` is YAML while the rest is TOML (stdlib `tomllib`, no extra dependency) -> convert to TOML in the risk-manager step.
- Secrets in URLs: FRED puts `api_key` in the query string, so exceptions can leak it -> `get_json` re-raises with `from None` and a message without the URL; covered by a test.
- Look-ahead: pivots need later bars to confirm -> `pivots()` never reports the last `window` bars; a test asserts truncating the data never changes earlier pivots. Keep this property for any new indicator.
- Generated data (`data/**/*.parquet`, `data/events/`) must stay in `.gitignore`; auto-push would otherwise publish it.
