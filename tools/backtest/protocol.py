"""過学習を避けるための検証手順。
1. look-ahead / contract 検査（落ちたら中止）
2. in-sample（前半）で成績・期間別の一貫性・コスト 2 倍・パラメータ感度
3. 対照 symbol（EURUSD）
4. holdout（後半）は --holdout 指定時のみ。実行は holdout_log.json に記録（見すぎ防止）
verdict は「基準を満たしたか」だけを言う。儲かるとは言わない。"""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from tools.analysis.report import load_validated
from tools.data import store
from tools.data.config import REPO_ROOT, data_dir, load_market_config
from tools.news.config import load_events_config
from tools.risk.config import load_risk_config
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import load_params, load_strategy

from .config import load_backtest_config
from .costs import Costs, build_costs
from .engine import blackout_mask, run_backtest
from .metrics import summarize

HOLDOUT_LOG = "holdout_log.json"
PARAMS_HASH_LENGTH = 12
STATUS_FAIL = "FAIL"
STATUS_PENDING = "IN_SAMPLE_PASSED_HOLDOUT_NOT_RUN"
STATUS_PASS = "CRITERIA_MET"


def params_hash(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()[:PARAMS_HASH_LENGTH]


def load_blackout_windows(events_path: Path, events_cfg: dict) -> list[tuple[pd.Timestamp, pd.Timestamp]] | None:
    """events.json から blackout 窓を作る。ファイルがなければ None（= 未適用）。"""
    if not events_path.exists():
        return None
    ccfg = events_cfg["calendar"]
    before, after = timedelta(hours=ccfg["blackout_before_hours"]), timedelta(hours=ccfg["blackout_after_hours"])
    windows = []
    for e in json.loads(events_path.read_text(encoding="utf-8")):
        if e["impact"] in ccfg["blackout_impacts"]:
            t = pd.Timestamp(e["time_utc"])
            windows.append((t - before, t + after))
    return windows


def build_signals(module, params: dict, d1: pd.DataFrame, h4: pd.DataFrame) -> pd.DataFrame:
    signals = module.generate_signals(d1, h4, params)
    errors = validate_signals(signals, h4)
    if errors:
        raise ValueError(f"signal が contract に違反: {errors}")
    return signals


def run_range(h4, signals, costs: Costs, blocked, lo: int, hi: int) -> pd.DataFrame:
    """[lo, hi) の bar だけでシミュレーション。signal は全期間で計算済み（因果的なので切り出して良い）。"""
    return run_backtest(
        h4.iloc[lo:hi].reset_index(drop=True),
        signals.iloc[lo:hi].reset_index(drop=True),
        costs,
        blocked[lo:hi],
    )


def consistency(trades: pd.DataFrame, h4: pd.DataFrame, lo: int, hi: int, n_windows: int) -> list[dict]:
    """in-sample を時間で n 等分し、各区間の損益（R）を出す。"""
    edges = pd.date_range(h4["time"].iloc[lo], h4["time"].iloc[hi - 1], periods=n_windows + 1)
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        part = trades[(trades["entry_time"] >= a) & (trades["entry_time"] < b)]
        out.append({"start": a.isoformat(), "end": b.isoformat(), "trades": len(part), "net_r": round(float(part["net_r"].sum()), 3)})
    return out


def vary(value, pct: float) -> list:
    """数値パラメータの ± pct% 変種。整数は最低でも ±1 動かす。"""
    out = []
    for sign in (-1, 1):
        v = value * (1 + sign * pct / 100)
        if isinstance(value, int):
            v = max(1, round(v))
            if v == value:
                v = max(1, value + sign)
        if v != value:
            out.append(v)
    return out


def sensitivity(module, params, d1, h4, costs, blocked, lo, hi, bt_cfg, risk_pct) -> dict:
    variants = []
    for key, value in params.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        for new in vary(value, bt_cfg["sensitivity"]["variation_pct"]):
            alt = {**params, key: new}
            trades = run_range(h4, build_signals(module, alt, d1, h4), costs, blocked, lo, hi)
            m = summarize(trades, risk_pct)
            variants.append({"param": key, "value": new, "trades": m["trades"], "profit_factor": m.get("profit_factor"), "expectancy_r": m.get("expectancy_r")})
    positive = [v for v in variants if v["expectancy_r"] is not None and v["expectancy_r"] > 0]
    return {"variants": variants, "positive_share": round(len(positive) / len(variants), 3) if variants else None}


def _holdout_log_path(bt_cfg: dict) -> Path:
    return REPO_ROOT / bt_cfg["run"]["report_dir"] / HOLDOUT_LOG


def record_holdout_run(bt_cfg: dict, strategy: str, symbol: str, phash: str, metrics: dict) -> list[dict]:
    """holdout を見た履歴を残し、同じ strategy+symbol の過去の実行を返す。"""
    path = _holdout_log_path(bt_cfg)
    log = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    previous = [r for r in log if r["strategy"] == strategy and r["symbol"] == symbol]
    log.append({
        "strategy": strategy, "symbol": symbol, "params_hash": phash,
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "trades": metrics.get("trades"), "profit_factor": metrics.get("profit_factor"),
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(log, indent=2), encoding="utf-8")
    return previous


def judge(report: dict, bt_cfg: dict, max_drawdown_pct: float) -> dict:
    crit = bt_cfg["criteria"]
    fails, warnings = [], []
    ins = report["in_sample"]

    if ins["trades"] < crit["min_trades"]:
        fails.append(f"in-sample のトレード数 {ins['trades']} < {crit['min_trades']}")
    pf = ins.get("profit_factor")
    if pf is None or pf < crit["min_profit_factor"]:
        fails.append(f"in-sample の PF {pf} < {crit['min_profit_factor']}")
    if ins.get("max_drawdown_pct", 0) > max_drawdown_pct:
        fails.append(f"最大 DD {ins['max_drawdown_pct']}% > risk 上限 {max_drawdown_pct}%（運用すれば停止していた）")

    windows = report["consistency"]
    share = sum(w["net_r"] > 0 for w in windows) / len(windows)
    report["profitable_window_share"] = round(share, 3)
    if share < crit["min_profitable_window_share"]:
        fails.append(f"黒字区間の割合 {share:.0%} < {crit['min_profitable_window_share']:.0%}")

    stress_pf = report["stress"].get("profit_factor")
    if stress_pf is None or stress_pf < crit["stress_min_profit_factor"]:
        fails.append(f"コスト{bt_cfg['costs']['stress_multiplier']}倍で PF {stress_pf} < {crit['stress_min_profit_factor']}")

    sens = report["sensitivity"]["positive_share"]
    if sens is None or sens < crit["min_sensitivity_positive_share"]:
        fails.append(f"パラメータ近傍で期待値プラスの割合 {sens} < {crit['min_sensitivity_positive_share']}")

    if crit["require_news_blackout"] and not report["assumptions"]["news_blackout_applied"]:
        fails.append("経済指標 blackout 未適用（data/events/events.json がない）")

    for name, ctrl in report["controls"].items():
        cpf = ctrl.get("profit_factor") if isinstance(ctrl, dict) else None
        if cpf is None or cpf < 1.0:
            warnings.append(f"対照 {name} で PF {cpf}（この戦略は対象 symbol 固有の可能性）")

    holdout = report["holdout"]
    if fails:
        status = STATUS_FAIL
    elif not holdout.get("run"):
        status = STATUS_PENDING
    else:
        hm = holdout["metrics"]
        hpf = hm.get("profit_factor")
        if hm["trades"] < crit["holdout_min_trades"]:
            fails.append(f"holdout のトレード数 {hm['trades']} < {crit['holdout_min_trades']}")
        if hpf is None or hpf < crit["holdout_min_profit_factor"]:
            fails.append(f"holdout の PF {hpf} < {crit['holdout_min_profit_factor']}")
        if holdout["previous_runs"]:
            warnings.append(f"この strategy+symbol の holdout は過去 {len(holdout['previous_runs'])} 回見ている（見すぎ注意）")
        status = STATUS_FAIL if fails else STATUS_PASS
    return {"status": status, "fails": fails, "warnings": warnings}


def evaluate_frames(
    strategy: str, module, params: dict, symbol: str, d1, h4, symbol_info: dict,
    windows, bt_cfg: dict, controls: dict, run_holdout: bool,
) -> tuple[dict, pd.DataFrame]:
    """controls = {symbol: (d1, h4, symbol_info)}。戻り値は (report, in-sample の trades)。"""
    market = load_market_config()
    hours = market["timeframe_hours"]
    tf = params["timeframes"]
    problems = check_no_lookahead(module.generate_signals, d1, h4, params, hours[tf["direction"]], hours[tf["signal"]])
    if problems:
        raise ValueError(f"未来参照の疑い。バックテストを中止: {problems}")

    risk_limits = load_risk_config()["limits"]
    risk_pct = risk_limits["risk_per_trade_pct"]
    costs = build_costs(symbol, symbol_info, bt_cfg)
    blocked = blackout_mask(h4["time"], windows or [])
    signals = build_signals(module, params, d1, h4)

    split = int(len(h4) * bt_cfg["run"]["in_sample_fraction"])
    ins_trades = run_range(h4, signals, costs, blocked, 0, split)
    stress_trades = run_range(h4, signals, costs.stressed(bt_cfg["costs"]["stress_multiplier"]), blocked, 0, split)

    report = {
        "strategy": strategy, "symbol": symbol, "params": params, "params_hash": params_hash(params),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data": {
            "h4_bars": len(h4), "first_bar": h4["time"].iloc[0].isoformat(), "last_bar": h4["time"].iloc[-1].isoformat(),
            "in_sample_end": h4["time"].iloc[split - 1].isoformat(),
        },
        "assumptions": {
            "fill": "次の H4 始値。買いは ask、売りは bid",
            "costs": {k: v for k, v in bt_cfg["costs"].items() if k != "swap_manual"},
            "swap_points_long": costs.swap_long_points, "swap_points_short": costs.swap_short_points,
            "news_blackout_applied": windows is not None,
            "risk_per_trade_pct_for_equity_only": risk_pct,
        },
        "in_sample": summarize(ins_trades, risk_pct),
        "consistency": consistency(ins_trades, h4, 0, split, bt_cfg["run"]["consistency_windows"]),
        "stress": summarize(stress_trades, risk_pct),
        "sensitivity": sensitivity(module, params, d1, h4, costs, blocked, 0, split, bt_cfg, risk_pct),
        "controls": {},
        "holdout": {"run": False},
    }

    for name, (cd1, ch4, cinfo) in controls.items():
        try:
            csplit = int(len(ch4) * bt_cfg["run"]["in_sample_fraction"])
            ccosts = build_costs(name, cinfo, bt_cfg)
            csignals = build_signals(module, params, cd1, ch4)
            cblocked = blackout_mask(ch4["time"], windows or [])
            report["controls"][name] = summarize(run_range(ch4, csignals, ccosts, cblocked, 0, csplit), risk_pct)
        except (ValueError, NotImplementedError) as e:
            report["controls"][name] = {"skipped": str(e)}

    if run_holdout:
        hold = run_range(h4, signals, costs, blocked, split, len(h4))
        metrics = summarize(hold, risk_pct)
        previous = record_holdout_run(bt_cfg, strategy, symbol, report["params_hash"], metrics)
        report["holdout"] = {"run": True, "metrics": metrics, "previous_runs": previous}

    report["verdict"] = judge(report, bt_cfg, risk_limits["max_drawdown_pct"])
    return report, ins_trades


def evaluate(strategy: str, symbol: str, run_holdout: bool) -> Path:
    """保存済みデータから実行し、report と trades を backtests/<strategy>/ に書く。"""
    bt_cfg, market = load_backtest_config(), load_market_config()
    base = data_dir(market)
    params, module = load_params(strategy), load_strategy(strategy)
    tf = params["timeframes"]

    def load(sym):
        d1, _ = load_validated(base, sym, tf["direction"], market)
        h4, _ = load_validated(base, sym, tf["signal"], market)
        info = json.loads((base / sym / store.SYMBOL_INFO_FILE).read_text(encoding="utf-8"))
        return d1, h4, info

    d1, h4, info = load(symbol)
    controls = {}
    for name in bt_cfg["run"]["control_symbols"]:
        if name != symbol:
            try:
                controls[name] = load(name)
            except FileNotFoundError:
                pass

    windows = load_blackout_windows(REPO_ROOT / bt_cfg["run"]["events_file"], load_events_config())
    report, trades = evaluate_frames(strategy, module, params, symbol, d1, h4, info, windows, bt_cfg, controls, run_holdout)

    out_dir = REPO_ROOT / bt_cfg["run"]["report_dir"] / strategy
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = out_dir / f"{symbol}_{stamp}.json"
    report_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    trades.assign(symbol=symbol, strategy=strategy, source="backtest").to_csv(out_dir / f"{symbol}_{stamp}_trades.csv", index=False)
    return report_path
