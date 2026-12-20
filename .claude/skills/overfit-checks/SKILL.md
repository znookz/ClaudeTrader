---
name: overfit-checks
description: Discipline for judging a backtest honestly - holdout use, parameter sensitivity, cost stress, control symbol, sample size. Use when interpreting results or when asked to improve a strategy after a backtest.
---

# overfit-checks

## Rules
1. **Holdout is looked at once.** Develop and tune only on in-sample. Run `--holdout` after the strategy is frozen. If it fails, you may not tweak and re-run the holdout as if new; any change after seeing it needs fresh data (more history, or forward demo trading). The log in `backtests/holdout_log.json` shows past looks; report them.
2. **Criteria are set before the test** (`config/backtest.toml [criteria]`). Never loosen a threshold after seeing a result. A change to criteria needs the user's approval and a note in `llm-docs/lessons.md`.
3. **Sensitivity**: a real edge survives +/-25% on each parameter. If only one setting is positive, it is noise.
4. **Cost stress**: if doubling spread/slippage/swap kills it, the margin is too thin for real fills.
5. **Control symbol** (EURUSD): failing is a warning, not a veto, but say it: the edge may be gold-specific.
6. **Sample size**: fewer than `min_trades` is inconclusive, not "promising". Swing H4 on 10 years yields few trades; say so.
7. **One variable at a time.** Do not search many strategies/parameters and report the best; if many were tried, say how many.

## Reporting
Lead with the verdict and the failing criteria. Then list what was not tested (regime changes, broker differences, live execution). No optimism words ("promising", "robust") unless every check passed with margin.
