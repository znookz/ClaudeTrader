"""エントリー候補を risk-manager 基準で判定する。承認なら終了コード 0、拒否なら 1。
実行例: python -m tools.risk.check --symbol XAUUSD --side long --price 2035 --stop-distance 18.5 --spread-points 25"""
import argparse
import json
import sys
from dataclasses import asdict

from tools.console import use_utf8_output
from tools.data import store
from tools.data.config import REPO_ROOT, data_dir, load_market_config

from .config import load_risk_config
from .manager import TradeRequest, evaluate, load_state

SIDES = {"long": 1, "short": -1}


def recent_median_spread(base, symbol: str, cfg: dict) -> float:
    df = store.load_bars(base, symbol, cfg["spread"]["timeframe"])
    if df is None or df.empty:
        raise FileNotFoundError(f"{symbol} のデータがない。--median-spread-points を指定するか mt5-fetch を実行する")
    return float(df["spread"].tail(cfg["spread"]["lookback_bars"]).median())


def main(argv: list[str]) -> int:
    use_utf8_output()
    p = argparse.ArgumentParser(description="エントリー候補の risk 判定")
    p.add_argument("--symbol", required=True)
    p.add_argument("--side", required=True, choices=SIDES)
    p.add_argument("--price", required=True, type=float)
    p.add_argument("--stop-distance", required=True, type=float)
    p.add_argument("--spread-points", required=True, type=float)
    p.add_argument("--median-spread-points", type=float, help="省略時は保存データの直近中央値")
    p.add_argument("--event-risk", default="clear", choices=["clear", "caution", "block"])
    p.add_argument("--volatility-regime", default="normal", choices=["low", "normal", "high"])
    args = p.parse_args(argv)

    cfg, market = load_risk_config(), load_market_config()
    base = data_dir(market)
    info = json.loads((base / args.symbol / store.SYMBOL_INFO_FILE).read_text(encoding="utf-8"))
    median = args.median_spread_points if args.median_spread_points is not None else recent_median_spread(base, args.symbol, cfg)
    state = load_state(REPO_ROOT / cfg["account"]["state_file"], cfg)

    req = TradeRequest(
        symbol=args.symbol, side=SIDES[args.side], price=args.price, stop_distance=args.stop_distance,
        spread_points=args.spread_points, median_spread_points=median,
        event_risk=args.event_risk, volatility_regime=args.volatility_regime,
    )
    decision = evaluate(req, state, info, cfg)
    print(json.dumps({"decision": asdict(decision), "state": asdict(state)}, indent=2, ensure_ascii=False))
    return 0 if decision.approved else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
