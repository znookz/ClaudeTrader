"""python -m recovery_bot                  รันสดแบบ dry-run (ออเดอร์เสมือน ไม่ส่งอะไร)
python -m recovery_bot --send-orders    ส่งออเดอร์เข้าบัญชี demo
python -m recovery_bot --backtest       จำลองย้อนหลังทุกวิธีเก็บคืน"""
import argparse
import json
import tomllib

import pandas as pd

from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT

from .core import METHODS, signals
from .live import Live
from .sim import Sim

CONFIG = REPO_ROOT / "config" / "recovery_bot.toml"


def backtest(cfg: dict) -> None:
    folder = REPO_ROOT / "data" / cfg["run"]["symbol"]
    bars = pd.read_parquet(folder / "M15.parquet")
    info = json.loads((folder / "symbol_info.json").read_text(encoding="utf-8"))
    capital, rules = cfg["sim"]["capital"], cfg["rules"]
    sig = signals(bars, rules)
    print(f"{cfg['run']['symbol']} M15 {bars['time'].iloc[0]:%Y-%m-%d} ถึง {bars['time'].iloc[-1]:%Y-%m-%d} "
          f"ทุน {capital:,.0f} USD (แตกแล้วเติมใหม่)")
    rows = {m: Sim(rules, m, info, capital, cfg["sim"]["slippage"]).run(bars, sig) for m in METHODS}
    print(pd.DataFrame(rows).to_string(float_format=lambda x: f"{x:,.2f}"))


def main() -> None:
    use_utf8_output()
    ap = argparse.ArgumentParser(prog="recovery_bot")
    ap.add_argument("--send-orders", action="store_true")
    ap.add_argument("--backtest", action="store_true")
    args = ap.parse_args()
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    if args.backtest:
        backtest(cfg)
        return

    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise SystemExit(f"ต่อ MT5 ไม่ได้: {mt5.last_error()}")
    try:
        Live(cfg, mt5, args.send_orders, REPO_ROOT / cfg["files"]["runtime_dir"]).run()
    except KeyboardInterrupt:
        pass
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
