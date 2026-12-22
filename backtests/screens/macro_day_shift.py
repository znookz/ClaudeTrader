"""macro_day の事前登録済み追加検定: 方向の系列を循環シフトし、「同じ日・同じ時刻・同じ stop で方向だけ違う」場合と比べる。
in-sample のみ。実行（repo root から）: python -m backtests.screens.macro_day_shift"""
import json

import numpy as np

from tools.analysis.report import load_validated
from tools.backtest.config import load_backtest_config
from tools.backtest.costs import build_costs
from tools.backtest.protocol import build_signals, load_event_times, make_sim, run_range, sim_config
from tools.data import store
from tools.data.config import REPO_ROOT, data_dir, load_market_config
from tools.news.config import load_events_config
from tools.risk.config import load_risk_config
from tools.strategy.loader import load_params, load_strategy

SYMBOL, MIN_SHIFT = "XAUUSDm", 30  # score は約 30 日の変化なので、それ未満のシフトは元とほぼ同じ


def main() -> None:
    market, bt = load_market_config(), load_backtest_config()
    base, params = data_dir(market), load_params("macro_day")
    h1, m15 = (load_validated(base, SYMBOL, params["timeframes"][k], market)[0] for k in ("direction", "signal"))
    info = json.loads((base / SYMBOL / store.SYMBOL_INFO_FILE).read_text(encoding="utf-8"))
    events = load_event_times(REPO_ROOT / bt["run"]["events_file"], load_events_config())
    costs = build_costs(SYMBOL, info, bt)
    sim = make_sim(m15, info, None, events, sim_config(params, bt), load_risk_config(), True)
    split = int(len(m15) * bt["run"]["in_sample_fraction"])
    signals = build_signals(load_strategy("macro_day"), params, h1, m15)
    entries = signals["enter_long"] | signals["enter_short"]

    r = {}
    for name in ("enter_long", "enter_short"):
        one = signals.assign(enter_long=False, enter_short=False)
        one[name] = entries
        r[name] = run_range(m15, one, costs, sim, 0, split).set_index("entry_time")["net_r"]
    days = r["enter_long"].index.intersection(r["enter_short"].index)
    long_r, short_r = r["enter_long"][days].to_numpy(), r["enter_short"][days].to_numpy()
    entry_open = m15["time"].shift(-1)
    side = signals["enter_long"].groupby(entry_open).first().reindex(days).to_numpy(bool)
    actual = np.where(side, long_r, short_r).mean()
    shifts = np.array([np.where(np.roll(side, k), long_r, short_r).mean() for k in range(MIN_SHIFT, len(side) - MIN_SHIFT)])
    print(json.dumps({
        "days": len(days), "long_share": round(float(side.mean()), 3), "macro_r_per_trade": round(float(actual), 4),
        "always_long_r": round(float(long_r.mean()), 4), "always_short_r": round(float(short_r.mean()), 4),
        "shifted_mean_r": round(float(shifts.mean()), 4), "p_shift": round(float((1 + (shifts >= actual).sum()) / (1 + len(shifts))), 4),
    }, indent=2))


if __name__ == "__main__":
    main()
