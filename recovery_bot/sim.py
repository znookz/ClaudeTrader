"""จำลองย้อนหลังบนแท่ง bid M15: เข้าที่ราคาเปิดแท่งถัดไป, ในแท่งเดียวกันคิด SL ก่อน TP"""
import pandas as pd

from .core import LONG, allowed, can_open, minutes, next_deficit, plan


class Sim:
    def __init__(self, rules: dict, method: str, info: dict, capital: float, slippage: float):
        self.r, self.method, self.capital, self.slip = rules, method, capital, slippage
        self.contract, self.point = info["trade_contract_size"], info["point"]
        self.balance = self.deposits = capital
        self.trade = None  # (side, lot, entry, sl, tp)
        self.trade_day = None
        self.deficit = 0.0
        self.trades: list[float] = []
        self.days: dict = {}  # วัน -> [กำไรปิดแล้ว, จำนวนไม้]
        self.blown = 0
        self.max_lot = self.max_deficit = self.max_dd = self.peak = 0.0

    def _close(self, price: float, day) -> None:
        side, lot, entry = self.trade[:3]
        pnl = (price - entry) * side * lot * self.contract
        self.trade = None
        if self.balance + pnl <= 0:  # แตก: ขาดทุนไม่เกินเงินในบัญชี แล้วเติมใหม่
            pnl = -self.balance
            self.blown += 1
            self.balance = self.capital
            self.deposits += self.capital
            self.deficit = 0.0
        else:
            self.balance += pnl
            self.deficit = next_deficit(self.deficit, pnl)
        self.trades.append(pnl)
        self.days[day][0] += pnl
        self.max_deficit = max(self.max_deficit, self.deficit)
        net = self.balance - self.deposits
        self.peak = max(self.peak, net)
        self.max_dd = max(self.max_dd, self.peak - net)

    def bar(self, t, o, h, l, spread, side, atr, h4) -> None:
        """side/atr/h4 = สัญญาณของแท่งก่อนหน้า (ปิดแล้ว)"""
        day = t.date()
        today = self.days.setdefault(day, [0.0, 0])
        minute = t.hour * 60 + t.minute
        if (side and not self.trade and can_open(self.r, t.weekday(), minute, spread, today[0], today[1])
                and allowed(self.method, self.deficit, side, h4)):
            lot, sl, tp = plan(self.r, self.method, self.deficit, atr, self.contract)
            entry = o + spread + self.slip if side == LONG else o - self.slip
            self.trade = (side, lot, entry, entry - side * sl, entry + side * tp)
            self.max_lot = max(self.max_lot, lot)
            today[1] += 1
            self.trade_day = day
        if not self.trade:
            return
        side, _, _, sl, tp = self.trade
        # ราคาปิดไม้: Buy = bid, Sell = ask
        x_open, adverse, favorable = (o, l, h) if side == LONG else (o + spread, h + spread, l + spread)
        if minute >= minutes(self.r["flat_utc"]) or self.trade_day != day:
            self._close(x_open - side * self.slip, day)
        elif (sl - adverse) * side >= 0:
            worst = sl if (x_open - sl) * side > 0 else x_open
            self._close(worst - side * self.slip, day)
        elif (favorable - tp) * side >= 0:
            self._close(tp, day)

    def run(self, bars: pd.DataFrame, sig: pd.DataFrame) -> dict:
        prev = sig.shift(1).fillna(0)
        for row, side, atr, h4 in zip(bars.itertuples(), prev["side"], prev["atr"], prev["h4"]):
            self.bar(row.time, row.open, row.high, row.low, row.spread * self.point, int(side), atr, int(h4))
        return self.summary()

    def summary(self) -> dict:
        days = [v for d, v in self.days.items() if d.weekday() < 5]
        traded = [v for v in days if v[1]]
        return {
            "trades": len(self.trades),
            "win_pct": 100 * sum(p > 0 for p in self.trades) / max(len(self.trades), 1),
            "days_traded": len(traded),
            "days_profit_pct": 100 * sum(v[0] > 0 for v in traded) / max(len(traded), 1),
            "blown": self.blown,
            "deposited": self.deposits,
            "net": self.balance - self.deposits,
            "max_drawdown": self.max_dd,
            "max_lot": self.max_lot,
            "max_deficit": self.max_deficit,
            "worst_trade": min(self.trades, default=0.0),
        }
