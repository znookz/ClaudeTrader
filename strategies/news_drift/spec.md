# news_drift - follow the first move after CPI / NFP / FOMC for one hour (trial 22)

Status: **FAILED in-sample (2026-12-22); listed on the demo bot by user decision for data collection only.** Spec, params and code committed (`5e9b03f`) before the run; holdout never opened.

## Hypothesis
After a high-impact US release the first 30 minutes show which way the surprise pushed gold, and slower participants extend that move for about an hour.

## Prior evidence (data-snooping, read this first)
`backtests/screens/screen2.py` already looked at this rule on the same data. Without a stop, 138 events: +2.16 USD gross at 1 h (se 1.46, t 1.5), -0.18 at 2 h, -0.40 at 4 h; 10-year H1 proxy +0.68 (se 0.69). The 1 h holding time is the best of three looks, so an in-sample result is biased upward and a marginal pass means little. Expected result: FAIL or inconclusive (about 95 trades).

## Rules
- **Events**: high-impact entries of `data/events/events.json` (CPI, NFP, FOMC). The published figure is not used, only the scheduled time.
- **Direction**: close of the M15 bar ending 30 minutes after the release (`settle_bars` 2) minus the close of the bar ending at the release. Up -> buy, down -> sell, zero -> no trade. No minimum-move filter.
- **Entry**: market at the next open.
- **Stop**: the larger of the initial move (full retracement) and 1.0 x ATR(24) on H1. No target.
- **Exit**: after 4 M15 bars (1 hour), or flat 20:45 UTC, or 15 minutes before another high-impact release.
- Entry window 07:00-19:30 UTC so that FOMC (18:00/19:00 UTC) is included; the shared news block after a release is shortened from 60 to 15 minutes for this strategy only.

## Pre-registered criteria
1. Standard criteria of `config/backtest.toml [criteria]` on the 4.2-year M15 in-sample window; EURUSDm control reported.
2. Side check: BUY and SELL each net positive.
3. News-spread check (`backtests/screens/news_drift_costs.py`): PF >= 1.0 with all costs x5. Stored bar spreads are close to constant (about 0.2 USD) and do not show the widening after a release.

The fade (opposite direction) and the split per event type are descriptive only. No rescue variant; holdout stays closed unless all pass.

## Demo
The user asked on 2026-12-22 to run news trading next to the other strategies on demo for real-use testing, whatever the backtest says. Entries lie inside the risk manager's 4-hour post-release blackout (`config/events.toml`), so they are rejected unless the user sets `config/execution.toml [news_trading] allow_post_release_entry = true`. The user turned it on in chat on 2026-12-22 (demo).

## Selection note
Trial 22 on the same gold history (21 variants tried, none passed).

## Result (in-sample, XAUUSDm M15, 2022-09-27 to 2025-09-15; holdout untouched)
| Item | Value |
|---|---|
| Trades / win rate | 98 / 45.9% (exits: time 56, stop 42) |
| Net R / per trade | **-8.8R / -0.090R** |
| Gross R / avg cost | -3.5R / 0.054R |
| Profit factor / at 2x costs / at 5x costs | 0.81 / 0.637 / 0.156 |
| Max drawdown | 12.5% (limit 10%) |
| Profitable time slices / positive parameter neighbours | 40% / 12.5% |
| Random baseline | p = 0.73 (random -0.053R per trade) |
| EURUSDm control PF | 0.386 |
| Side check | BUY -13.2R (54), SELL +4.4R (44) |
| Per event (descriptive) | CPI -4.9R (38), FOMC -4.2R (23), NFP +0.3R (37) |
| Fade (descriptive) | PF 1.08, +0.03R per trade |

- Fails six standard criteria, the side check and the news-spread check. The +2.16 USD hint of the screen covered all 138 events including the holdout period and had no stop; with a stop, on the in-sample part, gross is negative.
- Sensitivity artifact: `settle_bars` 1 gave 0 trades because the 15-minute news block cancels it. `settle_bars` 3 gave PF 1.30 on 91 trades; it is one of 8 neighbours and is not a new candidate.
- The screen used for the idea had looked at the holdout period, so the holdout is not clean for this hypothesis.
