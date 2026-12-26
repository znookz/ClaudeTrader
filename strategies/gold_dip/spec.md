# gold_dip (trial 51)
Status: untested. Method and criteria: `backtests/winrate_lab/spec.md`.
**Hypothesis**: the dip-in-uptrend effect of `index_dip` also exists in gold, which had a long uptrend in this period. The random baseline uses random long entries above the 200-day average, so the uptrend itself does not count as skill.
**Rules**: identical to `index_dip`, applied to XAUUSD. Silver is reported as a control and does not count.
**Fails when**: gold trends without dips, or a dip is the start of a reversal.
**Simplifications**: few trades (one symbol), so only a large edge can be seen.
