"""ดึงราคา D1/H1/M15 ของทุก symbol ใน config/winrate_lab.toml ไปไว้ที่ data/research (อ่านอย่างเดียว ไม่ส่งคำสั่งซื้อขาย)

python -m backtests.winrate_lab.fetch"""
import json
import time
import tomllib
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone

from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT, load_market_config
from tools.data.fetch import connect, fetch_rates, fetch_symbol_info

GROUPS = ("crosses", "majors", "others", "indices", "metals", "crypto", "indices_extra")
TICK_VALUE_RETRIES = 20


def load_config() -> dict:
    return tomllib.loads((REPO_ROOT / "config" / "winrate_lab.toml").read_text(encoding="utf-8"))


def fetch_symbol(symbol: str) -> str:
    cfg, market = load_config()["data"], load_market_config()
    mt5 = connect()
    out = REPO_ROOT / cfg["dir"] / symbol
    out.mkdir(parents=True, exist_ok=True)
    start = datetime.fromisoformat(cfg["start_utc"]).replace(tzinfo=timezone.utc)
    parts = []
    for tf in cfg["timeframes"]:
        df = fetch_rates(mt5, symbol, tf, market["timeframe_hours"][tf], start, market["broker"]["server_timezone"])
        df = df.drop_duplicates("time").sort_values("time").reset_index(drop=True)
        df.to_parquet(out / f"{tf}.parquet", index=False)
        parts.append(f"{tf} {len(df)} {df['time'].iloc[0]:%Y-%m-%d}..{df['time'].iloc[-1]:%Y-%m-%d}")
    info = fetch_symbol_info(mt5, symbol)
    for _ in range(TICK_VALUE_RETRIES):  # หลัง symbol_select ค่า tick_value อาจยังเป็น 0
        if info["trade_tick_value"] > 0:
            break
        time.sleep(0.25)
        info = fetch_symbol_info(mt5, symbol)
    (out / "symbol_info.json").write_text(json.dumps(info, indent=2, default=str), encoding="utf-8")
    return f"{symbol:9} " + " | ".join(parts) + f" | tick_value {info['trade_tick_value']:.4g}"


def main() -> None:
    use_utf8_output()
    cfg = load_config()["data"]
    symbols = [s for g in GROUPS for s in cfg[g]]
    with ProcessPoolExecutor(cfg["workers"]) as pool:
        for line in pool.map(fetch_symbol, symbols):
            print(line, flush=True)


if __name__ == "__main__":
    main()
