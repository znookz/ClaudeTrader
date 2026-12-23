"""จำลองย้อนหลังด้วยแท่ง bid: ฝั่งที่เป็นผลเสียของแท่งถูกคิดก่อนเสมอ"""
import pandas as pd

from .core import LONG, add_price, can_open, make_plan, next_deficit, stop_price


def h1_directions(times: pd.Series, closes: pd.Series, period: int) -> pd.Series:
    """ทิศของแต่ละแท่งเล็ก จาก H1 ที่ปิดแล้วเท่านั้น (index = เวลาเปิด H1 + 1 ชม.)"""
    h1 = pd.Series(closes.values, index=times).resample("1h").last().dropna()
    ema = h1.ewm(span=period, adjust=False).mean()
    d = (h1 > ema).astype(int) - (h1 < ema).astype(int)
    d.iloc[:period] = 0
    d.index = d.index + pd.Timedelta(hours=1)
    return d


class Sim:
    def __init__(self, rules: dict, info: dict, capital: float, slippage: float):
        self.r, self.capital, self.slip = rules, capital, slippage
        self.contract, self.point = info["trade_contract_size"], info["point"]
        self.swap = {LONG: info["swap_long"], -LONG: info["swap_short"]}
        self.triple = (info["swap_rollover3days"] - 1) % 7  # MT5 นับอาทิตย์ = 0
        self.balance = self.deposits = capital
        self.plan, self.pos, self.fees = None, [], 0.0  # pos = [(lot, ราคาเข้า)], fees = swap สะสม
        self.deficit = 0.0
        self.baskets, self.days = [], {}
        self.blown = 0
        self.max_dd = self.peak = 0.0
        self.max_levels = 0

    def _pnl(self, price: float) -> float:
        """price = ราคาที่ใช้ปิด (bid สำหรับ Buy, ask สำหรับ Sell)"""
        return sum(lot * (price - p) for lot, p in self.pos) * self.plan.side * self.contract + self.fees

    def _close(self, price: float, day, reason: str) -> None:
        pnl = self._pnl(price)
        self.balance += pnl
        self.baskets.append((day, reason, pnl, len(self.pos)))
        self.days[day]["realized"] += pnl
        self.deficit = next_deficit(self.deficit, pnl)
        self.plan, self.pos, self.fees = None, [], 0.0

    def _rollover(self, prev_date) -> None:
        if self.plan:
            nights = 3 if prev_date.weekday() == self.triple else 1
            self.fees += sum(lot for lot, _ in self.pos) * self.swap[self.plan.side] * self.point * self.contract * nights

    def bar(self, t, o, h, l, c, spread, side_signal) -> None:
        day, prev_day = t.date(), next(reversed(self.days), None)
        if day != prev_day:
            if prev_day is not None:
                self._rollover(prev_day)
            self.days[day] = {"realized": 0.0, "equity": 0.0}
        opened = False
        if not self.plan and side_signal and can_open(self.r, t.weekday(), t.hour * 60 + t.minute, spread,
                                                      self.days[day]["realized"]):
            self.plan = make_plan(self.r, side_signal, self.deficit)
            entry = o + spread + self.slip if side_signal == LONG else o - self.slip
            self.pos = [(self.plan.lots[0], entry)]
            opened = True
        if self.plan:
            self._manage(day, o, h, l, spread, opened)
        equity = self.balance
        if self.plan:
            equity += self._pnl(c if self.plan.side == LONG else c + spread)
        self.days[day]["equity"] = equity - self.deposits
        self.peak = max(self.peak, equity - self.deposits)
        self.max_dd = max(self.max_dd, self.peak - (equity - self.deposits))

    def _manage(self, day, o, h, l, spread, opened) -> None:
        side, first = self.plan.side, self.pos[0][1]
        stop = stop_price(self.plan, first)
        # ทุกราคาด้านล่างเป็น "ราคาปิดไม้": Buy = bid, Sell = ask
        x_open, adverse, favorable = (o, l, h) if side == LONG else (o + spread, h + spread, l + spread)
        added = False
        while (level := add_price(self.plan, first, len(self.pos))) is not None:
            entry_side_adverse = adverse + spread if side == LONG else adverse - spread
            if (level - entry_side_adverse) * side < 0:
                break
            entry_open = o + spread if side == LONG else o
            fill = entry_open if (level - entry_open) * side > 0 else level  # ช่องว่างราคา: เติมที่ราคาเปิด
            self.pos.append((self.plan.lots[len(self.pos)], fill + side * self.slip))
            added = True
        self.max_levels = max(self.max_levels, len(self.pos))
        hit_stop = (stop - adverse) * side >= 0
        worst = (stop if (stop - x_open) * side < 0 else x_open) - side * self.slip if hit_stop else adverse
        if self.balance + self._pnl(worst) <= 0:
            self._blow(day)
        elif hit_stop:
            self._close(worst, day, "stop")
        elif not added:
            total = sum(lot for lot, _ in self.pos)
            avg = sum(lot * p for lot, p in self.pos) / total
            target = avg + side * (self.plan.target_usd - self.fees) / (total * self.contract)
            if (favorable - target) * side >= 0:
                gap = not opened and (x_open - target) * side > 0
                self._close(x_open if gap else target, day, "target")

    def _blow(self, day) -> None:
        self.baskets.append((day, "blown", -self.balance, len(self.pos)))
        self.days[day]["realized"] -= self.balance
        self.blown += 1
        self.balance = self.capital
        self.deposits += self.capital
        self.plan, self.pos, self.fees, self.deficit = None, [], 0.0, 0.0

    def run(self, bars: pd.DataFrame) -> dict:
        signals = h1_directions(bars["time"], bars["close"], self.r["ema_period"])
        sig = signals.reindex(bars["time"], method="ffill").fillna(0).astype(int).to_numpy()
        for row, s in zip(bars.itertuples(), sig):
            self.bar(row.time, row.open, row.high, row.low, row.close, row.spread * self.point, int(s))
        return self.summary()

    def summary(self) -> dict:
        days = [d for day, d in self.days.items() if day.weekday() < 5]
        eq = [d["equity"] for d in days]
        change = [b - a for a, b in zip([0.0] + eq, eq)]
        last = next(reversed(self.days.values()))["equity"]  # equity - เงินที่ฝาก
        return {
            "weekdays": len(days),
            "days_closed_profit_pct": 100 * sum(d["realized"] > 0 for d in days) / len(days),
            "days_equity_up_pct": 100 * sum(x > 0 for x in change) / len(days),
            "baskets": len(self.baskets),
            "won": sum(b[1] == "target" for b in self.baskets),
            "stopped": sum(b[1] == "stop" for b in self.baskets),
            "blown": self.blown,
            "max_levels": self.max_levels,
            "deposited": self.deposits,
            "final_equity": last + self.deposits,
            "net": last,
            "max_drawdown": self.max_dd,
            "worst_basket": min((b[2] for b in self.baskets), default=0.0),
        }
