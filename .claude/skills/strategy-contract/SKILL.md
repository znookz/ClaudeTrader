---
name: strategy-contract
description: Code a strategy to the shared signal contract and prove it has no look-ahead. Use when writing or changing strategies/<name>/strategy.py.
---

# strategy-contract

Contract and schema: `llm-docs/strategy-contract.md`. Read it first. Reference implementation: `strategies/donchian_trend/strategy.py`.

## Steps
1. Spec exists and is approved (see strategy-spec).
2. `strategy.py` exposes `generate_signals(d1, h4, params) -> DataFrame` (pure function, no I/O, no globals).
3. Parameters come from `params.toml` (loaded by `tools.strategy.loader.load_params`); no constants in code.
4. Join D1 onto H4 only with `tools.strategy.mtf.attach_closed_bars`. Never merge on D1 open time: that reads a day that has not finished.
5. Reuse `tools.analysis` indicators; do not re-implement.
6. Add tests in `tests/` and run:
   ```
   .venv\Scripts\python.exe -W error -m unittest discover -s tests -t .
   ```
   Required: `validate_signals` returns no errors, and `check_no_lookahead` returns no problems.
7. Hand off to backtester. State: "not backtested".

## Pitfalls (see llm-docs/lessons.md)
- `shift(-1)`, centered rolling windows, or full-series statistics (mean, max, quantile over all data) leak the future.
- A Donchian/rolling level must be shifted by 1 so the current bar is not part of its own breakout level.
