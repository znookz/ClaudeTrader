"""news_drift の事前登録済み追加検定: 発表後の spread 拡大を想定した高コスト、および逆張り（方向を反転）との比較。in-sample のみ。
実行（repo root から）: python -m backtests.screens.news_drift_costs"""
import json

from tools.analysis.report import load_validated
from tools.backtest.config import load_backtest_config
from tools.backtest.costs import build_costs
from tools.backtest.metrics import summarize
from tools.backtest.protocol import build_signals, load_event_times, make_sim, run_range, sim_config
from tools.data import store
from tools.data.config import REPO_ROOT, data_dir, load_market_config
from tools.news.config import load_events_config
from tools.risk.config import load_risk_config
from tools.strategy.loader import load_params, load_strategy

SYMBOL, NEWS_COST_MULTIPLE = "XAUUSDm", 5


def main() -> None:
    market, bt, risk = load_market_config(), load_backtest_config(), load_risk_config()
    base, params = data_dir(market), load_params("news_drift")
    h1, m15 = (load_validated(base, SYMBOL, params["timeframes"][k], market)[0] for k in ("direction", "signal"))
    info = json.loads((base / SYMBOL / store.SYMBOL_INFO_FILE).read_text(encoding="utf-8"))
    events = load_event_times(REPO_ROOT / bt["run"]["events_file"], load_events_config())
    costs = build_costs(SYMBOL, info, bt)
    sim = make_sim(m15, info, None, events, sim_config(params, bt), risk, True)
    split = int(len(m15) * bt["run"]["in_sample_fraction"])
    signals = build_signals(load_strategy("news_drift"), params, h1, m15)
    fade = signals.rename(columns={"enter_long": "enter_short", "enter_short": "enter_long"})
    for name, sig, c in (("normal", signals, costs), (f"cost_x{NEWS_COST_MULTIPLE}", signals, costs.stressed(NEWS_COST_MULTIPLE)), ("fade", fade, costs)):
        trades = run_range(m15, sig, c, sim, 0, split)
        m = summarize(trades, risk["limits"]["risk_per_trade_pct"])
        sides = trades.groupby("side")["net_r"].agg(["count", "sum"]).round(2).to_dict("index")
        print(name, {k: m.get(k) for k in ("trades", "profit_factor", "expectancy_r", "total_r", "gross_total_r", "avg_cost_r")}, sides)
        if name == "normal":
            print(trades["exit_reason"].value_counts().to_dict())
            print(trades.groupby(trades["entry_reason"].str.split().str[1])["net_r"].agg(["count", "sum"]).round(2).to_dict("index"))


if __name__ == "__main__":
    main()
