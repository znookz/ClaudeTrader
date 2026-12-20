"""risk-manager の判定。すべての新規エントリーはこの evaluate を通る（veto 権限）。
拒否理由は 1 つで止めず、該当するものをすべて返す。"""
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

PERCENT = 100
FLOOR_EPSILON = 1e-9
EVENT_BLOCK = "block"
EVENT_CAUTION = "caution"
REGIME_HIGH = "high"


@dataclass
class AccountState:
    equity: float
    peak_equity: float
    day_start_equity: float
    week_start_equity: float
    open_positions: int = 0
    open_risk_money: float = 0.0
    consecutive_losses: int = 0
    halted: bool = False


@dataclass
class TradeRequest:
    symbol: str
    side: int  # 1 long / -1 short
    price: float
    stop_distance: float
    spread_points: float
    median_spread_points: float
    event_risk: str = "clear"
    volatility_regime: str = "normal"


@dataclass
class Decision:
    approved: bool
    lots: float = 0.0
    risk_money: float = 0.0
    risk_pct: float = 0.0
    rejections: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def initial_state(cfg: dict) -> AccountState:
    start = cfg["account"]["starting_balance"]
    return AccountState(equity=start, peak_equity=start, day_start_equity=start, week_start_equity=start)


def apply_closed_trade(state: AccountState, pnl_money: float, released_risk_money: float) -> None:
    """決済した損益を反映し、連敗数・ピーク・建玉リスクを更新する。"""
    state.equity += pnl_money
    state.peak_equity = max(state.peak_equity, state.equity)
    if pnl_money < 0:
        state.consecutive_losses += 1
    elif pnl_money > 0:
        state.consecutive_losses = 0
    state.open_positions = max(0, state.open_positions - 1)
    state.open_risk_money = max(0.0, state.open_risk_money - released_risk_money)


def register_open(state: AccountState, risk_money: float) -> None:
    state.open_positions += 1
    state.open_risk_money += risk_money


def start_new_day(state: AccountState) -> None:
    state.day_start_equity = state.equity


def start_new_week(state: AccountState) -> None:
    state.week_start_equity = state.equity


def save_state(path: Path, state: AccountState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(state), indent=2), encoding="utf-8")


def load_state(path: Path, cfg: dict) -> AccountState:
    if not path.exists():
        return initial_state(cfg)
    return AccountState(**json.loads(path.read_text(encoding="utf-8")))


def _loss_pct(reference: float, equity: float) -> float:
    return (reference - equity) / reference * PERCENT


def _floor_to_step(value: float, step: float) -> float:
    decimals = max(0, -int(math.floor(math.log10(step))))
    return round(math.floor(value / step + FLOOR_EPSILON) * step, decimals)


def evaluate(req: TradeRequest, state: AccountState, info: dict, cfg: dict) -> Decision:
    lim, sz = cfg["limits"], cfg["sizing"]
    rej: list[str] = []
    warn: list[str] = []

    # --- 口座レベル ---
    if state.halted:
        rej.append("手動停止中（ユーザーの再開指示が必要）")
    dd = _loss_pct(state.peak_equity, state.equity)
    if dd >= lim["max_drawdown_pct"]:
        rej.append(f"ドローダウン {dd:.2f}% が上限 {lim['max_drawdown_pct']}% に到達。ユーザーの確認まで停止")
    day = _loss_pct(state.day_start_equity, state.equity)
    if day >= lim["max_daily_loss_pct"]:
        rej.append(f"日次損失 {day:.2f}% が上限 {lim['max_daily_loss_pct']}% に到達")
    week = _loss_pct(state.week_start_equity, state.equity)
    if week >= lim["max_weekly_loss_pct"]:
        rej.append(f"週次損失 {week:.2f}% が上限 {lim['max_weekly_loss_pct']}% に到達")
    if state.consecutive_losses >= lim["max_consecutive_losses"]:
        rej.append(f"{state.consecutive_losses} 連敗。ユーザーの確認まで停止")
    if state.open_positions >= lim["max_open_positions"]:
        rej.append(f"建玉数 {state.open_positions} が上限 {lim['max_open_positions']} に到達")

    # --- 市場レベル ---
    spread_price = req.spread_points * info["point"]
    if req.median_spread_points > 0 and req.spread_points > req.median_spread_points * lim["max_spread_median_multiple"]:
        rej.append(f"spread {req.spread_points:g}pt が直近中央値 {req.median_spread_points:g}pt の {lim['max_spread_median_multiple']} 倍超")
    if req.stop_distance < lim["min_stop_spread_multiple"] * spread_price:
        rej.append(f"stop 距離 {req.stop_distance:g} が spread {spread_price:g} の {lim['min_stop_spread_multiple']} 倍未満（コスト負け）")
    if req.event_risk == EVENT_BLOCK:
        rej.append("重要指標の blackout 中")

    # --- リスク率 ---
    multiplier = 1.0
    if req.event_risk == EVENT_CAUTION:
        multiplier *= sz["event_caution_risk_multiplier"]
        warn.append(f"指標が近いためリスクを {sz['event_caution_risk_multiplier']} 倍に縮小")
    if req.volatility_regime == REGIME_HIGH:
        multiplier *= sz["high_volatility_risk_multiplier"]
        warn.append(f"高ボラのためリスクを {sz['high_volatility_risk_multiplier']} 倍に縮小")
    risk_pct = lim["risk_per_trade_pct"] * multiplier
    target_risk = state.equity * risk_pct / PERCENT

    # --- ロット計算（stop を slippage 分だけ広げて保守的に） ---
    effective_stop = req.stop_distance + sz["slippage_buffer_spread_multiple"] * spread_price
    tick_value = info.get("trade_tick_value_loss") or info["trade_tick_value"]
    loss_per_lot = effective_stop / info["trade_tick_size"] * tick_value
    lots = _floor_to_step(target_risk / loss_per_lot, info["volume_step"])

    if lots < info["volume_min"]:
        min_risk_pct = info["volume_min"] * loss_per_lot / state.equity * PERCENT
        rej.append(f"最小ロット {info['volume_min']:g} でもリスク {min_risk_pct:.2f}% で、許容 {risk_pct:.2f}% を超える")
        lots = 0.0
    lots = min(lots, info["volume_max"])
    risk_money = lots * loss_per_lot

    if lots > 0:
        notional = lots * info["trade_contract_size"] * req.price
        if notional / state.equity > sz["max_notional_leverage"]:
            rej.append(f"想定元本が資産の {notional / state.equity:.1f} 倍（上限 {sz['max_notional_leverage']} 倍）")
        total = state.open_risk_money + risk_money
        if total > state.equity * lim["max_total_risk_pct"] / PERCENT:
            rej.append(f"建玉リスク合計 {total / state.equity * PERCENT:.2f}% が上限 {lim['max_total_risk_pct']}% 超")

    approved = not rej
    return Decision(
        approved=approved,
        lots=lots if approved else 0.0,
        risk_money=round(risk_money, 2) if approved else 0.0,
        risk_pct=round(risk_money / state.equity * PERCENT, 3) if approved else 0.0,
        rejections=rej,
        warnings=warn,
    )
