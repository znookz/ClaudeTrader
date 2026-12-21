"""config/market.toml の全 symbol / timeframe を取得 → 検証 → 保存する。
実行: python -m tools.data.update"""
import sys
from datetime import datetime, timedelta, timezone

from tools.console import use_utf8_output

from . import fetch, store
from .config import data_dir, load_market_config
from .validate import validate_bars

DAYS_PER_YEAR = 365


def main() -> int:
    use_utf8_output()
    cfg = load_market_config()
    base = data_dir(cfg)
    tz_name = cfg["broker"]["server_timezone"]
    mt5 = fetch.connect()
    failed = False
    try:
        for symbol in cfg["market"]["symbols"]:
            store.save_symbol_info(base, symbol, fetch.fetch_symbol_info(mt5, symbol))
            for tf in cfg["market"]["timeframes"]:
                tf_hours = cfg["timeframe_hours"][tf]
                last = store.last_bar_time(base, symbol, tf)
                start = (
                    last.to_pydatetime()
                    if last is not None
                    else datetime.now(timezone.utc) - timedelta(days=DAYS_PER_YEAR * cfg["market"]["history_years"])
                )
                new = fetch.fetch_rates(mt5, symbol, tf, tf_hours, start, tz_name)
                merged = store.merge_bars(store.load_bars(base, symbol, tf), new)
                report = validate_bars(merged, tf_hours, cfg)
                label = f"{symbol} {tf}: {len(merged)} bars"
                for w in report.warnings:
                    print(f"[WARN] {label}: {w}")
                if report.ok:
                    store.write_bars(base, symbol, tf, merged)
                    print(f"[OK]   {label}")
                else:
                    failed = True
                    for e in report.errors:
                        print(f"[ERROR] {label}: {e}")
    finally:
        mt5.shutdown()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
