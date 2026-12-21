"""過学習を避けるための検証手順。
1. look-ahead / contract 検査（落ちたら中止）
2. in-sample（前半）で成績・期間別の一貫性・コスト 2 倍・パラメータ感度
3. 対照 symbol（EURUSD）
4. holdout（後半）は --holdout 指定時のみ。実行は holdout_log.json に記録（見すぎ防止）
verdict は「基準を満たしたか」だけを言う。儲かるとは言わない。"""
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from tools.analysis.report import load_validated
from tools.data import store
from tools.data.config import REPO_ROOT, data_dir, load_market_config
from tools.news.config import load_events_config
from tools.risk.config import load_risk_config
from tools.strategy.base import validate_signals
from tools.strategy.checks import check_no_lookahead
from tools.strategy.loader import PROFILE_INTRADAY, load_params, load_strategy
from tools.strategy.session import minutes_of_day, parse_hhmm

from .config import load_backtest_config
from .costs import Costs, build_costs
from .baseline import random_baseline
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


def load_event_times(events_path: Path, events_cfg: dict) -> list[pd.Timestamp] | None:
    """blackout 対象（高インパクト）の指標時刻。ファイルがなければ None（= 未適用）。"""
    if not events_path.exists():
        return None
    impacts = events_cfg["calendar"]["blackout_impacts"]
    return [pd.Timestamp(e["time_utc"]) for e in json.loads(events_path.read_text(encoding="utf-8")) if e["impact"] in impacts]


@dataclass
class Sim:
    """engine に渡すシミュレーション条件（bar ごとの mask と上限）。"""
    blocked: np.ndarray
    flat: np.ndarray | None = None
    max_stop: float | None = None
    min_stop: float | None = None
    penetration: float = 0.0


def intraday_masks(times: pd.Series, event_times: list[pd.Timestamp] | None, icfg: dict) -> tuple[np.ndarray, np.ndarray]:
    """day trading 用: (新規エントリー禁止 bar, 全決済 bar)。時間外・指標前後を含む。"""
    minute = minutes_of_day(times)
    # pandas 3 の to_numpy() は読み取り専用になり得るので、書き換える配列は明示的にコピーする
    flat = np.array(((minute >= parse_hhmm(icfg["flat_time_utc"])) | (minute < parse_hhmm(icfg["session_start_utc"]))).to_numpy(), dtype=bool)
    blocked = np.zeros(len(times), dtype=bool)
    before, after = pd.Timedelta(minutes=icfg["news_block_before_min"]), pd.Timedelta(minutes=icfg["news_block_after_min"])
    flat_before = pd.Timedelta(minutes=icfg["news_flat_before_min"])
    for t in event_times or []:
        blocked |= ((times >= t - before) & (times <= t + after)).to_numpy()
        flat |= ((times >= t - flat_before) & (times < t)).to_numpy()
    return blocked, flat


def max_stop_distance(info: dict, spread_price: float, risk_cfg: dict) -> float:
    """最小ロットで許容リスクに収まる stop 距離の上限（risk-manager の計算と同じ式）。"""
    risk_money = risk_cfg["account"]["starting_balance"] * risk_cfg["limits"]["risk_per_trade_pct"] / 100
    loss_per_price_unit = info["volume_min"] * info["trade_tick_value"] / info["trade_tick_size"]
    return risk_money / loss_per_price_unit - risk_cfg["sizing"]["slippage_buffer_spread_multiple"] * spread_price


def sim_config(params: dict, bt_cfg: dict) -> dict:
    """flat / blackout の時刻は strategy の params["intraday"] を優先する（strategy 側のセッション判定と必ず同じ値にする）。
    params に intraday がなければ config/backtest.toml の [intraday] がそのまま使われる。"""
    return {**bt_cfg, "intraday": params["intraday"]} if "intraday" in params else bt_cfg


def make_sim(h4: pd.DataFrame, info: dict, windows, event_times, bt_cfg: dict, risk_cfg: dict, intraday: bool) -> Sim:
    if not intraday:
        return Sim(blocked=blackout_mask(h4["time"], windows or []))
    blocked, flat = intraday_masks(h4["time"], event_times, bt_cfg["intraday"])
    spread_price = float(h4["spread"].median()) * info["point"]
    return Sim(
        blocked=blocked, flat=flat, max_stop=max_stop_distance(info, spread_price, risk_cfg),
        min_stop=risk_cfg["limits"]["min_stop_spread_multiple"] * spread_price,
        penetration=bt_cfg["intraday"]["limit_penetration_spread_multiple"],
    )


def eligible_entry_mask(h4: pd.DataFrame, params: dict, sim: Sim, signal_hours: float) -> np.ndarray:
    """戦略が新規エントリーを出せる bar（ランダム基準が同じ条件で抽選するため）。"""
    ok = ~sim.blocked
    if params.get("profile") == PROFILE_INTRADAY:
        session = params["intraday"]
        close_minute = minutes_of_day(h4["time"] + pd.Timedelta(hours=signal_hours))
        in_session = ((close_minute >= parse_hhmm(session["session_start_utc"])) & (close_minute <= parse_hhmm(session["last_entry_utc"]))).to_numpy()
        ok = ok & in_session & ~sim.flat
    return ok


def build_signals(module, params: dict, d1: pd.DataFrame, h4: pd.DataFrame) -> pd.DataFrame:
    signals = module.generate_signals(d1, h4, params)
    errors = validate_signals(signals, h4)
    if errors:
        raise ValueError(f"signal が contract に違反: {errors}")
    return signals


def run_range(h4, signals, costs: Costs, sim: Sim, lo: int, hi: int) -> pd.DataFrame:
    """[lo, hi) の bar だけでシミュレーション。signal は全期間で計算済み（因果的なので切り出して良い）。"""
    return run_backtest(
        h4.iloc[lo:hi].reset_index(drop=True),
        signals.iloc[lo:hi].reset_index(drop=True),
        costs,
        sim.blocked[lo:hi],
        flat=None if sim.flat is None else sim.flat[lo:hi],
        max_stop_distance=sim.max_stop,
        limit_penetration_spread_multiple=sim.penetration,
        min_stop_distance=sim.min_stop,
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


def sensitivity(module, params, d1, h4, costs, sim, lo, hi, bt_cfg, risk_pct) -> dict:
    variants = []
    excluded = set(params.get("sensitivity_exclude", []))
    for key, value in params.items():
        if key in excluded or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        for new in vary(value, bt_cfg["sensitivity"]["variation_pct"]):
            alt = {**params, key: new}
            trades = run_range(h4, build_signals(module, alt, d1, h4), costs, sim, lo, hi)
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

    baseline = report.get("random_baseline")
    if baseline is not None:
        if "skipped" in baseline:
            warnings.append(f"ランダム基準との比較なし: {baseline['skipped']}")
        elif baseline["p_value"] > crit["max_random_baseline_p_value"]:
            fails.append(
                f"ランダム入りと区別できない（期待値 {baseline['strategy']['expectancy_r']}R、ランダム平均 "
                f"{baseline['random']['expectancy_r_mean']}R、p={baseline['p_value']} > {crit['max_random_baseline_p_value']}）"
            )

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
    windows, bt_cfg: dict, controls: dict, run_holdout: bool, event_times=None,
) -> tuple[dict, pd.DataFrame]:
    """controls = {symbol: (d1, h4, symbol_info)}。戻り値は (report, in-sample の trades)。
    swing は windows（blackout 窓）、intraday（params の profile）は event_times（指標時刻）で指標リスクを扱う。"""
    market = load_market_config()
    hours = market["timeframe_hours"]
    tf = params["timeframes"]
    problems = check_no_lookahead(module.generate_signals, d1, h4, params, hours[tf["direction"]], hours[tf["signal"]])
    if problems:
        raise ValueError(f"未来参照の疑い。バックテストを中止: {problems}")

    risk_cfg = load_risk_config()
    risk_limits = risk_cfg["limits"]
    risk_pct = risk_limits["risk_per_trade_pct"]
    intraday = params.get("profile") == PROFILE_INTRADAY
    news_applied = (event_times is not None) if intraday else (windows is not None)
    costs = build_costs(symbol, symbol_info, bt_cfg)
    sim = make_sim(h4, symbol_info, windows, event_times, sim_config(params, bt_cfg), risk_cfg, intraday)
    signals = build_signals(module, params, d1, h4)

    split = int(len(h4) * bt_cfg["run"]["in_sample_fraction"])
    ins_trades = run_range(h4, signals, costs, sim, 0, split)
    stress_trades = run_range(h4, signals, costs.stressed(bt_cfg["costs"]["stress_multiplier"]), sim, 0, split)

    report = {
        "strategy": strategy, "symbol": symbol, "params": params, "params_hash": params_hash(params),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data": {
            "h4_bars": len(h4), "first_bar": h4["time"].iloc[0].isoformat(), "last_bar": h4["time"].iloc[-1].isoformat(),
            "in_sample_end": h4["time"].iloc[split - 1].isoformat(),
        },
        "assumptions": {
            "fill": "market=次の bar の始値、stop/limit=有効期間内に価格が触れたとき。買いは ask、売りは bid",
            "profile": "intraday" if intraday else "swing",
            "costs": {k: v for k, v in bt_cfg["costs"].items() if k != "swap_manual"},
            "swap_points_long": costs.swap_long_points, "swap_points_short": costs.swap_short_points,
            "news_blackout_applied": news_applied,
            "risk_per_trade_pct_for_equity_only": risk_pct,
        },
        "in_sample": summarize(ins_trades, risk_pct),
        "consistency": consistency(ins_trades, h4, 0, split, bt_cfg["run"]["consistency_windows"]),
        "stress": summarize(stress_trades, risk_pct),
        "random_baseline": random_baseline(
            h4, signals, ins_trades, costs, sim, 0, split, eligible_entry_mask(h4, params, sim, hours[tf["signal"]]),
            bt_cfg["baseline"]["runs"], bt_cfg["baseline"]["seed"], bt_cfg["baseline"]["min_trades"],
        ),
        "executability": {
            "max_stop_distance_at_min_lot": None if sim.max_stop is None else round(sim.max_stop, 4),
            "min_stop_distance_vs_spread": None if sim.min_stop is None else round(sim.min_stop, 4),
            "signals_skipped_min_lot_in_sample": ins_trades.attrs.get("skipped_min_lot", 0),
            "signals_skipped_stop_too_tight_in_sample": ins_trades.attrs.get("skipped_too_tight", 0),
            "trades_in_sample": len(ins_trades),
        },
        "sensitivity": sensitivity(module, params, d1, h4, costs, sim, 0, split, bt_cfg, risk_pct),
        "controls": {},
        "holdout": {"run": False},
    }

    for name, (cd1, ch4, cinfo) in controls.items():
        try:
            csplit = int(len(ch4) * bt_cfg["run"]["in_sample_fraction"])
            ccosts = build_costs(name, cinfo, bt_cfg)
            csignals = build_signals(module, params, cd1, ch4)
            csim = make_sim(ch4, cinfo, windows, event_times, sim_config(params, bt_cfg), risk_cfg, intraday)
            report["controls"][name] = summarize(run_range(ch4, csignals, ccosts, csim, 0, csplit), risk_pct)
        except (ValueError, NotImplementedError) as e:
            report["controls"][name] = {"skipped": str(e)}

    if run_holdout:
        hold = run_range(h4, signals, costs, sim, split, len(h4))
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

    events_path, events_cfg = REPO_ROOT / bt_cfg["run"]["events_file"], load_events_config()
    windows = load_blackout_windows(events_path, events_cfg)
    event_times = load_event_times(events_path, events_cfg)
    report, trades = evaluate_frames(
        strategy, module, params, symbol, d1, h4, info, windows, bt_cfg, controls, run_holdout, event_times=event_times,
    )

    out_dir = REPO_ROOT / bt_cfg["run"]["report_dir"] / strategy
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_path = out_dir / f"{symbol}_{stamp}.json"
    report_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    trades.assign(symbol=symbol, strategy=strategy, source="backtest").to_csv(out_dir / f"{symbol}_{stamp}_trades.csv", index=False)
    return report_path
