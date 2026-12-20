trigger: Read before loading, writing or interpreting any file under data/ (price bars or symbol_info.json).

# Data schema

## Bars: `data/<SYMBOL>/<TF>.parquet`
Symbols/timeframes: `config/market.toml`. One row per closed bar, ascending by `time`, unique `time`.

| Column | Type | Note |
|---|---|---|
| time | datetime64[*, UTC] | bar open time, converted from broker server time |
| open, high, low, close | float | price |
| tick_volume | int | ticks in bar (not real volume) |
| spread | int | spread in points at bar open; multiply by symbol `point` for price |
| real_volume | int | usually 0 on FX/CFD |

The still-forming bar is never stored.

## Symbol info: `data/<SYMBOL>/symbol_info.json`
MT5 `symbol_info` as JSON plus `fetched_at_utc`. Fields the backtester needs:
`point`, `digits`, `trade_contract_size`, `trade_tick_size`, `trade_tick_value`,
`volume_min`, `volume_max`, `volume_step`, `swap_long`, `swap_short`, `swap_mode`, `swap_rollover3days`.

## Rules
- All times are UTC. Never mix with broker server time.
- `data/raw/` is gitignored; parquet files under `data/<SYMBOL>/` are also local data, do not commit large files without asking.
