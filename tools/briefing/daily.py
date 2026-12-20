"""保存済みデータから briefing を作る。注文は出さない。
実行: python -m tools.briefing.daily [--symbol S] [--strategy NAME] [--refresh-data]"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import tomllib

from tools.analysis.config import load_analysis_config
from tools.analysis.report import load_validated
from tools.backtest.config import load_backtest_config
from tools.backtest.protocol import params_hash
from tools.console import use_utf8_output
from tools.data import store
from tools.data import update as data_update
from tools.data.config import REPO_ROOT, data_dir, load_market_config
from tools.execution.config import load_execution_config
from tools.execution.safety import latest_backtest_status
from tools.news.config import load_events_config
from tools.news.event_calendar import load_events
from tools.news.macro import compute_macro
from tools.risk.config import load_risk_config
from tools.risk.manager import load_state
from tools.strategy.loader import load_params, load_strategy

from .build import STATUS_NONE, build_briefing, render_markdown

BRIEFING_CONFIG_PATH = REPO_ROOT / "config" / "briefing.toml"


def load_briefing_config(path: Path = BRIEFING_CONFIG_PATH) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def main(argv: list[str]) -> int:
    use_utf8_output()
    run_cfg = load_execution_config()["run"]
    p = argparse.ArgumentParser(description="trade plan の briefing（注文は出さない）")
    p.add_argument("--symbol", default=run_cfg["symbol"])
    p.add_argument("--strategy", default=None, help="省略すると監視モード（戦略なし、シグナルなし）。戦略名を渡すとその戦略で判定する")
    p.add_argument("--refresh-data", action="store_true", help="先に MT5 からデータを更新する")
    args = p.parse_args(argv)

    if args.refresh_data:
        data_update.main()

    market, risk_cfg = load_market_config(), load_risk_config()
    events_cfg, backtest_cfg = load_events_config(), load_backtest_config()
    base = data_dir(market)
    analysis_cfg = load_analysis_config()
    atf = analysis_cfg["timeframes"]  # 概況（technical）は strategy の TF に関係なく D1 / H4
    technical_frames = (
        load_validated(base, args.symbol, atf["direction"], market)[0],
        load_validated(base, args.symbol, atf["signal"], market)[0],
    )
    if args.strategy:
        params, module = load_params(args.strategy), load_strategy(args.strategy)
        tf = params["timeframes"]
        d1, _ = load_validated(base, args.symbol, tf["direction"], market)
        h4, _ = load_validated(base, args.symbol, tf["signal"], market)
    else:  # 監視モード: 鮮度の判定は概況と同じ D1 / H4 で行う
        params, module = {"timeframe_hours": market["timeframe_hours"], "timeframes": atf}, None
        d1, h4 = technical_frames
    info = json.loads((base / args.symbol / store.SYMBOL_INFO_FILE).read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)

    try:
        macro, macro_error = compute_macro(events_cfg, now.date()), None
    except Exception as e:  # FRED キー未設定・通信失敗でも briefing は出す（macro は文脈情報）
        macro, macro_error = None, f"{type(e).__name__}: {e}"

    status = (
        latest_backtest_status(args.strategy, params_hash(params), REPO_ROOT / backtest_cfg["run"]["report_dir"])[0]
        if args.strategy else STATUS_NONE
    )
    briefing = build_briefing(
        symbol=args.symbol, strategy=args.strategy, params=params, module=module, d1=d1, h4=h4, symbol_info=info,
        events=load_events(REPO_ROOT / backtest_cfg["run"]["events_file"]), macro=macro, macro_error=macro_error,
        strategy_status=status, risk_state=load_state(REPO_ROOT / risk_cfg["account"]["state_file"], risk_cfg),
        risk_cfg=risk_cfg, analysis_cfg=analysis_cfg, events_cfg=events_cfg,
        stale_data_hours=load_briefing_config()["briefing"]["stale_data_hours"], now=now, technical_frames=technical_frames,
    )

    text = render_markdown(briefing)
    out_dir = REPO_ROOT / load_briefing_config()["briefing"]["output_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{now:%Y-%m-%d}_{args.symbol}"
    (out_dir / f"{stem}.md").write_text(text, encoding="utf-8")
    (out_dir / f"{stem}.json").write_text(json.dumps(briefing, indent=2, default=str), encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
