"""MetaTrader5 ปลอม: ป้อนแท่งตามนาฬิกาจำลอง และทำตัวเป็นโบรกเกอร์แบบ hedging สำหรับทดสอบโหมด demo"""
from bisect import bisect_right
from types import SimpleNamespace as NS

TF = {"H4": 14400, "H1": 3600, "M15": 900, "M5": 300}


class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO = 0
    TIMEFRAME_H4, TIMEFRAME_H1, TIMEFRAME_M15, TIMEFRAME_M5 = "H4", "H1", "M15", "M5"
    ORDER_TYPE_BUY, ORDER_TYPE_SELL = 0, 1
    TRADE_ACTION_DEAL, TRADE_ACTION_SLTP = 1, 6
    ORDER_TIME_GTC = 0
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2
    TRADE_RETCODE_DONE = 10009
    DEAL_ENTRY_IN, DEAL_ENTRY_OUT = 0, 1
    DEAL_REASON_SL, DEAL_REASON_TP = 4, 5

    def __init__(self, bars, now, trade_mode=0, allow_send=False):
        self.bars, self.now, self.trade_mode, self.allow_send = bars, now, trade_mode, allow_send
        self.times = {n: [b.t for b in s] for n, s in bars.items()}
        self.sent, self.checked, self.pos, self.deals = [], [], [], []
        self.balance, self.tick_value, self.connected, self.trade_allowed = 10000.0, 1.0, True, True
        self.send_mode = "ok"  # ok / timeout_filled / reject / no_sl
        self.server_shift = 0.0
        self.base = "M15"
        self.ticket = 100
        self.login = 12345678

    def clock(self):
        return self.now

    def last_error(self):
        return (-1, "fake")

    def initialize(self):
        return True

    def shutdown(self):
        pass

    def symbol_select(self, *_):
        return True

    def symbol_info(self, _):
        return NS(point=0.01, trade_tick_size=0.01, trade_tick_value=self.tick_value, trade_tick_value_loss=self.tick_value, volume_min=0.01, volume_max=200.0,
                  volume_step=0.01, trade_stops_level=0, digits=2, swap_mode=1, swap_long=0.0, swap_short=0.0, swap_rollover3days=3, filling_mode=3)

    def terminal_info(self):
        return NS(connected=self.connected, trade_allowed=self.trade_allowed, tradeapi_disabled=False, maxbars=100000)

    def account_info(self):
        return NS(login=self.login, server="Fake-Demo", balance=self.balance, trade_mode=self.trade_mode, trade_allowed=True, trade_expert=True, margin_mode=2)

    def copy_rates_from_pos(self, _, tf, start, count):
        n = bisect_right(self.times[tf], self.now)
        seq = self.bars[tf][max(0, n - count):n]
        return [{"time": b.t, "open": b.o / 100, "high": b.h / 100, "low": b.l / 100, "close": b.c / 100, "spread": b.spread} for b in seq]

    def symbol_info_tick(self, _):
        b = self.bars[self.base][bisect_right(self.times[self.base], self.now) - 1]
        return NS(bid=b.o / 100, ask=(b.o + b.spread) / 100, time_msc=(self.now + self.server_shift) * 1000)

    def order_calc_profit(self, kind, _, lot, a, b):
        return (b - a) * (1 if kind == 0 else -1) * 100 * lot * self.tick_value

    def order_check(self, req):
        self.checked.append(req)
        return NS(retcode=0, comment="Done")

    def positions_get(self, symbol=None):
        return tuple(self.pos)

    def _deal(self, p, entry, price, profit, reason, magic):
        self.deals.append(NS(position_id=p.identifier, entry=entry, price=price, profit=profit, commission=0.0, swap=0.0, fee=0.0, time=int(self.now),
                             reason=reason, magic=magic, symbol=p.symbol))
        self.balance += profit

    def order_send(self, req):
        assert self.allow_send, "dry_run เรียก order_send!"
        self.sent.append(req)
        if req["action"] == self.TRADE_ACTION_SLTP:
            return NS(retcode=10016, price=0, comment="Invalid stops")
        if "position" in req:
            p = self.pos.pop()
            self._deal(p, 1, req["price"], self.order_calc_profit(p.type, "", p.volume, p.price_open, req["price"]), 3, req["magic"])
            return NS(retcode=10009, price=req["price"], comment="")
        if self.send_mode == "reject":
            return NS(retcode=10019, price=0, comment="No money")
        self.ticket += 1
        no_sl = self.send_mode == "no_sl"
        p = NS(ticket=self.ticket, identifier=self.ticket, magic=req["magic"], symbol=req["symbol"], type=req["type"], volume=req["volume"], price_open=req["price"],
               sl=0.0 if no_sl else req["sl"], tp=0.0 if no_sl else req["tp"])
        self.pos.append(p)
        self._deal(p, 0, req["price"], 0.0, 3, req["magic"])
        return None if self.send_mode == "timeout_filled" else NS(retcode=10009, price=req["price"], comment="")

    def broker_exit(self, b):
        """SL/TP ฝั่งโบรกเกอร์ตามแท่ง b (ใช้กฎเดียวกับ backtest แต่ไม่มี slippage)"""
        for p in list(self.pos):
            buy, off = p.type == 0, 0 if p.type == 0 else b.spread
            sl = (b.l if buy else -(b.h + off)) <= (1 if buy else -1) * round(p.sl * 100)
            tp = (b.h if buy else -(b.l + off)) >= (1 if buy else -1) * round(p.tp * 100)
            if sl or tp:
                px = p.sl if sl else p.tp
                self.pos.remove(p)
                self._deal(p, 1, px, self.order_calc_profit(p.type, "", p.volume, p.price_open, px), 4 if sl else 5, p.magic)

    def history_deals_get(self, *a, position=None):
        return tuple(d for d in self.deals if position is None or d.position_id == position)
