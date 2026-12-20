---
name: strategy-spec
description: Write or revise a trading strategy spec (hypothesis, exact rules, parameters, failure modes, falsification criteria) before any code. Use whenever a new strategy idea or a change to an existing strategy is requested.
---

# strategy-spec

Each strategy lives in `strategies/<name>/` with `spec.md`, `params.toml`, `strategy.py`. Write the spec first; reference: `strategies/donchian_trend/spec.md`.

## spec.md sections (all required)
1. **Status**: `untested` until backtester signs off. Never write "profitable" without a backtest report.
2. **Hypothesis**: why this edge should exist, in 2-3 sentences. No hypothesis, no strategy.
3. **Rules**: decision at H4 bar close, fill at next open. Direction filter, entry, initial stop, exit. Unambiguous enough that two people code the same thing.
4. **Parameters**: list with values and why. Prefer conventional round values; every extra parameter is overfit risk. Count them.
5. **Expected failure modes**: market conditions where it loses.
6. **What would falsify it**: concrete thresholds (profit factor, drawdown, parameter sensitivity, EURUSD control) decided before testing.
7. **Known simplifications**.

## Rules
- Gold swing scope: D1 direction, H4 signal. Other timeframes need user approval.
- Do not size positions or set account-level risk; that is risk-manager.
- Do not tune parameters to a backtest here. Parameter search is backtester's job, with out-of-sample checks.
- Prefer few, simple rules over many filters.
