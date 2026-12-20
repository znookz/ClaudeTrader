---
name: data-validate
description: Validate stored price bars for corruption, gaps and spread outliers. Use before backtesting or trading on a series, or when data quality is in doubt.
---

# data-validate

Validation lives in `tools/data/validate.py` (`validate_bars`). Thresholds are in `config/market.toml` `[validation]`.

## Errors (series is unusable, not written)
- duplicate `time`, non-ascending `time`
- price <= 0
- OHLC inconsistency (high below open/close/low, low above open/close/high)

## Warnings (usable, must be reported)
- gap longer than `max_gap_hours`
- mid-week gap (starts Mon-Thu) longer than `missing_bar_multiple` x timeframe: missing bars
- bar spread above `spread_outlier_multiple` x median: outlier

## Usage
```python
from tools.data import store
from tools.data.config import data_dir, load_market_config
from tools.data.validate import validate_bars

cfg = load_market_config()
df = store.load_bars(data_dir(cfg), "XAUUSD", "H4")
report = validate_bars(df, cfg["timeframe_hours"]["H4"], cfg)
```

Do not "fix" bars silently. Report warnings to the requester; backtester decides whether a gap invalidates a test.
Tests: `.venv\Scripts\python.exe -m unittest discover -s tests -t .`
