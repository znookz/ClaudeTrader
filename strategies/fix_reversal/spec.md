# fix_reversal (trial 65)
Status: **NOT SUPPORTED** in-sample (9,898 trades, win 47.2%, PF 0.87, 7 of 9 criteria failed); no bot. Method and criteria: `backtests/winrate_lab/spec.md` (round 4).
**Hypothesis**: customers need dollars at the daily fixings; dealers buy them beforehand, which lifts the dollar, and it falls back afterwards (Krohn, Mueller, Whelan 2024). The effect repeats every day and is about twice the cost on this account in the chosen legs.
**Rules** (every trading day; clock times follow the daylight saving of each city):
- EURUSD: buy 10:00 Tokyo, close 01:45 New York; sell 02:00, close 08:15; buy 11:00, close 16:00 New York.
- GBPUSD: sell 02:00, close 08:15; buy 11:00, close 16:00 New York.
- USDJPY: sell 10:00 Tokyo, close 01:45 New York.
Stop 1 x ATR(14 days). No entry within 4 hours of major US news, no position over the 17:00 rollover.
**Fails when**: the effect fades after publication; spread rises; news trends through the window.
**Simplifications**: enters 5 minutes after the 9:55 Tokyo fixing because bars are 15 minutes long.
