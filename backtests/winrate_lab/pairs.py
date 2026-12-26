"""trial 67: ส่วนต่างของสองตลาดที่เกี่ยวกัน (ซื้อตัวหนึ่ง ขายอีกตัวเท่ากันเป็นเงิน) เมื่อห่างผิดปกติรอให้กลับมา · กติกาอยู่ใน spec.md
กำไรขาดทุนเป็นสัดส่วนของเงินต่อขา แล้วหารด้วยระยะ stop (R) · ต้นทุนคิดทั้งสองขา"""
import json

import numpy as np
import pandas as pd

from backtests.winrate_lab.fetch import load_config
from backtests.winrate_lab.run import WIDE_SPREAD_FROM, WIDE_SPREAD_TO, group_of
from tools.backtest.config import load_backtest_config
from tools.backtest.costs import build_costs, rollover_charges
from tools.backtest.engine import blackout_mask
from tools.backtest.protocol import load_blackout_windows, params_hash, vary
from tools.data.config import REPO_ROOT
from tools.news.config import load_events_config
from tools.strategy.session import parse_hhmm
from tools.strategy.winrate import ny_clock, since_rollover

H1_MINUTES = 60
DAYS_PER_YEAR = 365
RULE_KEYS = ("lookback_days", "entry_z", "stop_sd", "max_hold_days")


class Leg:
    """ราคา สเปรด และ swap ของหนึ่งขา เป็นสัดส่วนของราคา"""

    def __init__(self, symbol: str, bars: pd.DataFrame, info: dict, costs, conservative_pct: float, wide: np.ndarray, wide_multiple: float):
        point, price = info["point"], bars["open"].to_numpy(float)
        spread = bars["spread"].astype(float)
        spread = spread.where(spread > 0, spread[spread > 0].median()).to_numpy() * point
        self.symbol, self.open, self.close = symbol, price, bars["close"].to_numpy(float)
        self.spread = spread * np.where(wide, wide_multiple, 1.0)
        self.slip = costs.slippage_spread_multiple
        # swap วันนี้เป็นจุดคงที่ จึงแปลงเป็นสัดส่วนของราคาวันนี้แล้วใช้กับทุกปี
        self.swap = {1: costs.swap_long_points * point / info["bid"], -1: costs.swap_short_points * point / info["bid"]}
        self.conservative = {s: -conservative_pct / 100 / DAYS_PER_YEAR for s in (1, -1)}
        self.min_notional_usd = info["volume_min"] * info["trade_tick_value"] / info["trade_tick_size"] * info["bid"]

    def fill(self, i, side, opening: bool, cost: float):
        """ราคาที่ได้จริงที่ราคาเปิดแท่ง i · side คือฝั่งของไม้ ไม่ใช่ของคำสั่ง"""
        buying = side > 0 if opening else side < 0
        s = self.spread[i] * cost
        slip = self.slip * s
        return np.where(buying, self.open[i] + s + slip, self.open[i] - slip)


class Pair:
    def __init__(self, first: str, second: str, end: pd.Timestamp | None = None):
        cfg, bt = load_config(), load_backtest_config()
        test, base = cfg["test"], REPO_ROOT / cfg["data"]["dir"]
        self.name, self.rule = f"{first}/{second}", {k: cfg["pairs"][k] for k in RULE_KEYS}
        self.cut = pd.Timestamp(test["in_sample_end_utc"], tz="UTC")
        end = end or self.cut

        def load(symbol):
            df = pd.read_parquet(base / symbol / "H1.parquet")
            return df[(df["time"] >= pd.Timestamp(test["start_utc"], tz="UTC")) & (df["time"] < end)]

        both = load(first).merge(load(second), on="time", suffixes=("_a", "_b")).reset_index(drop=True)
        self.time = both["time"]
        offset, _ = ny_clock(self.time)
        offset = offset.to_numpy()
        wide = (offset >= WIDE_SPREAD_FROM) | (offset < WIDE_SPREAD_TO)
        self.tradable = ~wide
        self.decide = np.flatnonzero(offset + H1_MINUTES == since_rollover(parse_hhmm(cfg["pairs"]["decision_ny"])))
        legs = []
        for symbol, tag in ((first, "_a"), (second, "_b")):
            info = json.loads((base / symbol / "symbol_info.json").read_text(encoding="utf-8"))
            bars = both[[f"{c}{tag}" for c in ("open", "close", "spread")]].rename(columns=lambda c: c[:-2])
            costs = build_costs(symbol, info, bt)
            legs.append(Leg(symbol, bars, info, costs, cfg["conservative_swap_annual_pct"][group_of(cfg, symbol)], wide, test["rollover_spread_multiple"]))
        self.a, self.b = legs
        self.calendar = costs
        windows = load_blackout_windows(REPO_ROOT / bt["run"]["events_file"], load_events_config())
        if windows is None:
            raise SystemExit("ไม่มีปฏิทินข่าว")
        self.blocked = blackout_mask(self.time, windows)
        self.nights = np.concatenate([[0], np.cumsum([rollover_charges(x, y, costs) for x, y in zip(self.time, self.time.iloc[1:])])])

    def z(self, lookback: int) -> tuple[np.ndarray, np.ndarray]:
        """(z, ส่วนเบี่ยงเบนมาตรฐาน) ของ log ratio ณ เวลาตัดสินใจแต่ละวัน ใช้เฉพาะราคาที่ปิดแล้ว"""
        s = pd.Series(np.log(self.a.close[self.decide]) - np.log(self.b.close[self.decide]))
        mean, sd = s.rolling(lookback).mean(), s.rolling(lookback).std(ddof=0)
        return ((s - mean) / sd).to_numpy(), sd.to_numpy()

    def move(self, i, j, side):
        """กำไรก่อนต้นทุนต่อเงินหนึ่งขา ตั้งแต่ราคาเปิดแท่ง i ถึงราคาเปิดแท่ง j"""
        return side * (self.a.open[j] / self.a.open[i] - self.b.open[j] / self.b.open[i])

    def pnl(self, i, j, side, cost: float = 1.0, conservative: bool = False):
        """กำไรสุทธิต่อเงินหนึ่งขา · side 1 = ซื้อตัวแรก ขายตัวหลัง"""
        total = 0.0
        nights = self.nights[j] - self.nights[i]
        for leg, s in ((self.a, side), (self.b, -side)):
            bought, sold = leg.fill(i, s, True, cost), leg.fill(j, s, False, cost)
            table = leg.conservative if conservative else leg.swap
            total = total + s * (sold - bought) / leg.open[i] + np.where(s > 0, table[1], table[-1]) * nights * cost
        return total

    def trades(self, rule: dict | None = None) -> list[dict]:
        r = rule or self.rule
        z, sd = self.z(r["lookback_days"])
        out, pos, last = [], None, len(self.time) - 1
        order = {int(row): k for k, row in enumerate(self.decide)}
        for i in range(int(self.decide[0]), last):
            k = order.get(i)
            if pos:
                pos["days"] += k is not None
                adverse = -pos["side"] * ((self.a.close[i] / self.a.open[pos["i"]]) - (self.b.close[i] / self.b.open[pos["i"]]))
                reason = "stop" if adverse >= pos["stop"] and self.tradable[i + 1] else None
                if not reason and k is not None:
                    reason = "signal" if z[k] * pos["side"] >= 0 else "time" if pos["days"] >= r["max_hold_days"] else None
                if reason:
                    out.append({**pos, "j": i + 1, "reason": reason})
                    pos = None
            elif k is not None and np.isfinite(z[k]) and abs(z[k]) >= r["entry_z"] and not self.blocked[i + 1]:
                pos = {"i": i + 1, "side": -1 if z[k] > 0 else 1, "stop": r["stop_sd"] * sd[k], "z": z[k], "days": 0}
        if pos and pos["i"] < last:
            out.append({**pos, "j": last, "reason": "end_of_data"})
        return out

    def net_r(self, trades: list[dict], **kwargs) -> np.ndarray:
        i, j, side, stop = (np.array([t[k] for t in trades]) for k in ("i", "j", "side", "stop"))
        return self.pnl(i, j, side, **kwargs) / stop if len(trades) else np.array([])

    def fixed_exit(self, i, side, stop, hold) -> np.ndarray:
        """net R เมื่อออกหลัง hold แท่งหรือโดน stop · คิดต้นทุนอีกวิธี (ต่อขาแยกกัน) เพื่อตรวจกับ pnl และใช้กับฝั่งสุ่ม"""
        last = len(self.time) - 1
        j, active = np.minimum(i + hold, last), np.ones(len(i), bool)
        for k in range(int(hold.max())):
            row = np.minimum(i + k, last - 1)
            path = side * (self.a.close[row] / self.a.open[i] - self.b.close[row] / self.b.open[i])
            hit = active & (i + k < j) & (path <= -stop) & self.tradable[row + 1]
            j[hit], active[hit] = row[hit] + 1, False
        cost = 0.0
        for leg, s in ((self.a, side), (self.b, -side)):
            half = leg.spread * leg.slip
            at_open = leg.spread[i] * (s > 0) + half[i]
            at_close = leg.spread[j] * (s < 0) + half[j]
            cost = cost + (at_open + at_close) / leg.open[i] - np.where(s > 0, leg.swap[1], leg.swap[-1]) * (self.nights[j] - self.nights[i])
        return (self.move(i, j, side) - cost) / stop


def pair_sample(names: tuple[str, str]) -> dict:
    cfg, bt, pair = load_config(), load_backtest_config(), Pair(*names)
    trades = pair.trades()
    net = pair.net_r(trades)
    i, j, side, stop = (np.array([t[k] for t in trades]) for k in ("i", "j", "side", "stop"))
    gross = pair.move(i, j, side) / stop
    table = pd.DataFrame({
        "symbol": pair.name, "entry_time": pair.time.iloc[i].to_numpy(), "exit_time": pair.time.iloc[j].to_numpy(), "side": side, "stop_distance": stop,
        "gross_r": gross, "net_r": net, "cost_r": gross - net, "bars_held": j - i, "exit_reason": [t["reason"] for t in trades],
        "entry_reason": [f"z = {t['z']:.2f}" for t in trades], "min_lot_risk_usd": stop * max(pair.a.min_notional_usd, pair.b.min_notional_usd),
    })
    for c in ("entry_time", "exit_time"):
        table[c] = pd.to_datetime(table[c], utc=True)
    variants = {}
    for key, value in pair.rule.items():
        for new in vary(value, bt["sensitivity"]["variation_pct"]):
            variants[f"{key}={new:g}"] = pair.net_r(pair.trades({**pair.rule, key: new})).tolist()
    _, sd = pair.z(pair.rule["lookback_days"])
    ok = np.isfinite(sd) & (pair.decide + 1 < len(pair.time) - 1)
    ok[ok] &= ~pair.blocked[pair.decide[ok] + 1]
    runs, n = cfg["test"]["random_runs"], len(trades)
    rng = np.random.default_rng([cfg["test"]["seed"], *pair.name.encode()])
    pick = rng.choice(np.flatnonzero(ok), runs * n)
    sides = np.where(rng.random(runs * n) < (side == 1).mean(), 1, -1)
    rand = pair.fixed_exit(pair.decide[pick] + 1, sides, pair.rule["stop_sd"] * sd[pick], rng.choice(j - i, runs * n)).reshape(runs, n)
    return {
        "trial": "pairs_revert", "symbol": pair.name, "hash": params_hash(cfg["pairs"]), "first": pair.time.iloc[0], "last": pair.time.iloc[-1], "skipped_tight": 0, "trades": table,
        "stress": pair.net_r(trades, cost=cfg["round4"]["stress_multiplier"]).tolist(), "conservative": pair.net_r(trades, conservative=True).tolist(),
        "variants": variants, "random": [(float(x), n) for x in rand.sum(axis=1)], "engine_difference": float(np.abs(pair.fixed_exit(i, side, stop, j - i) - net).max()),
    }
