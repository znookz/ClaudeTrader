"""Opening Range Breakout（orb_gold）のシグナル生成。仕様は strategies/orb_gold/spec.md。
各セッションの開始から or_bars 本の M15 でレンジを作り、その後の最初の『終値』ブレイクで成行エントリーする。
時刻は市場ごとの現地時間（夏時間は tz が処理）。レンジは確定済みの bar だけで作るので未来参照はない。"""
import numpy as np
import pandas as pd

from .session import parse_hhmm

LONG, SHORT = 1, -1
MINUTES_PER_HOUR = 60
EMPTY_REASON = ""


def _session_triggers(m15: pd.DataFrame, s: dict, p: dict, bar_minutes: int) -> dict:
    """1 セッション分の (first_break 位置, レンジ上下端, 現地分) を日ごとに求める。"""
    local = m15["time"].dt.tz_convert(s["tz"])
    day = local.dt.date
    minute = local.dt.hour * MINUTES_PER_HOUR + local.dt.minute

    or_start = parse_hhmm(s["or_start_local"])
    or_end = or_start + p["or_bars"] * bar_minutes
    in_range = (minute >= or_start) & (minute < or_end)

    high = m15["high"].where(in_range).groupby(day).transform("max")
    low = m15["low"].where(in_range).groupby(day).transform("min")
    complete = in_range.groupby(day).transform("sum") == p["or_bars"]  # 欠けた bar があればその日は見送る

    # レンジ確定後の bar で、終値がその bar の終わりまでにエントリー期限内
    open_for_entry = (minute >= or_end) & (minute + bar_minutes <= parse_hhmm(s["last_entry_local"]))
    close = m15["close"]
    broke_up = open_for_entry & complete & (close > high)
    broke_down = open_for_entry & complete & (close < low)
    broke = broke_up | broke_down
    first = broke & (broke.groupby(day).cumsum() == 1)  # その日の最初のブレイクだけ

    exit_start = parse_hhmm(s["exit_local"])
    return {
        "first": first.to_numpy(), "up": broke_up.to_numpy(), "high": high.to_numpy(), "low": low.to_numpy(),
        "exit_bar": ((minute >= exit_start) & (minute < exit_start + bar_minutes)).to_numpy(),
    }


def generate_orb_signals(h1: pd.DataFrame, m15: pd.DataFrame, params: dict) -> pd.DataFrame:
    p = params
    n = len(m15)
    bar_minutes = int(round(p["timeframe_hours"][p["timeframes"]["signal"]] * MINUTES_PER_HOUR))
    close = m15["close"].to_numpy()

    enter_long, enter_short = np.zeros(n, bool), np.zeros(n, bool)
    exit_any = np.zeros(n, bool)
    stop_distance, stop_price, tp_distance = (np.full(n, np.nan) for _ in range(3))
    reasons = np.full(n, EMPTY_REASON, dtype=object)

    for s in p["sessions"]:
        t = _session_triggers(m15, s, p, bar_minutes)
        exit_any |= t["exit_bar"]
        for i in np.flatnonzero(t["first"]):
            side = LONG if t["up"][i] else SHORT
            high, low = t["high"][i], t["low"][i]
            span = high - low
            stop = high - p["stop_fraction"] * span if side == LONG else low + p["stop_fraction"] * span
            planned = (close[i] - stop) * side
            if planned <= 0:
                continue
            (enter_long if side == LONG else enter_short)[i] = True
            stop_distance[i], stop_price[i], tp_distance[i] = planned, stop, p["rr"] * planned
            where = "เหนือ" if side == LONG else "ต่ำกว่า"
            stop_text = "กึ่งกลางกรอบ" if p["stop_fraction"] == 0.5 else f"{p['stop_fraction']:g} ของกรอบ"
            reasons[i] = (
                f"ORB {s['name']}: กรอบ {p['or_bars'] * bar_minutes} นาทีแรก {low:.2f}-{high:.2f}, M15 ปิด {close[i]:.2f} {where}กรอบ "
                f"(ปิดจริง ไม่ใช่แค่ไส้เทียน) | SL {stop:.2f} ({stop_text}), TP {p['rr']:g}R"
            )

    return pd.DataFrame(
        {
            "time": m15["time"], "enter_long": enter_long, "enter_short": enter_short,
            "exit_long": exit_any.copy(), "exit_short": exit_any.copy(),
            "stop_distance": stop_distance, "entry_reason": reasons,
            "entry_type": np.full(n, "market", dtype=object), "entry_price": np.full(n, np.nan),
            "entry_expiry_bars": np.ones(n), "take_profit_distance": tp_distance, "stop_price": stop_price,
        }
    )
