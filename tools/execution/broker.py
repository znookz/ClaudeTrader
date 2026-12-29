"""broker 抽象。bot 本体はこの interface だけに依存する（テストは偽 broker で行う）。
MT5Broker は実際の MT5 demo 口座でしか検証できない。初回は --send-orders なし（dry-run）で確認すること。"""
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import pandas as pd

from tools.data import fetch
from tools.data.timeutil import server_time_to_utc

REASON_STOP = "stop"
REASON_TARGET = "target"
REASON_MANUAL = "manual"


@dataclass
class Quote:
    bid: float
    ask: float
    spread_points: float


@dataclass
class Position:
    id: int
    symbol: str
    side: int
    lots: float
    open_price: float
    stop_price: float
    open_time: pd.Timestamp


@dataclass
class OrderResult:
    ok: bool
    message: str = ""
    position_id: int | None = None
    fill_price: float | None = None
    order_id: int | None = None  # 待機注文（limit）の ticket。約定後はそのまま position_id になる


@dataclass
class PendingOrder:
    id: int
    side: int
    level: float
    expiry: pd.Timestamp | None


@dataclass
class DealSummary:
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    profit: float
    swap: float
    commission: float
    exit_reason: str


class Broker(Protocol):
    def is_demo(self) -> bool: ...
    def equity(self) -> float: ...
    def get_bars(self, symbol: str, timeframe: str, hours: float, start_utc: datetime) -> pd.DataFrame: ...
    def symbol_info(self, symbol: str) -> dict: ...
    def quote(self, symbol: str) -> Quote: ...
    def open_positions(self, symbol: str, magic: int) -> list[Position]: ...
    def market_order(self, symbol: str, side: int, lots: float, stop_price: float, comment: str, magic: int, deviation: int, tp_price: float | None = None) -> OrderResult: ...
    def place_limit_order(self, symbol: str, side: int, lots: float, level: float, stop_price: float, tp_price: float | None, expiry_utc: datetime, comment: str, magic: int) -> OrderResult: ...
    def pending_orders(self, symbol: str, magic: int) -> list[PendingOrder]: ...
    def cancel_order(self, order_id: int) -> OrderResult: ...
    def close_position(self, position: Position, deviation: int) -> OrderResult: ...
    def move_stop(self, position: Position, stop_price: float) -> OrderResult: ...
    def closed_deal_summary(self, position_id: int) -> DealSummary | None: ...


class MT5Broker:
    def __init__(self, mt5, server_timezone: str, filling_modes: list[str]):
        self.mt5 = mt5
        self.tz = server_timezone
        self.filling_modes = filling_modes

    def is_demo(self) -> bool:
        return self.mt5.account_info().trade_mode == self.mt5.ACCOUNT_TRADE_MODE_DEMO

    def equity(self) -> float:
        return float(self.mt5.account_info().equity)

    def get_bars(self, symbol, timeframe, hours, start_utc):
        return fetch.fetch_rates(self.mt5, symbol, timeframe, hours, start_utc, self.tz)

    def symbol_info(self, symbol):
        return fetch.fetch_symbol_info(self.mt5, symbol)

    def quote(self, symbol):
        tick = self.mt5.symbol_info_tick(symbol)
        point = self.mt5.symbol_info(symbol).point
        return Quote(bid=tick.bid, ask=tick.ask, spread_points=round((tick.ask - tick.bid) / point, 1))

    def _to_utc(self, epoch: int) -> pd.Timestamp:
        return server_time_to_utc(pd.Series([epoch]), self.tz).iloc[0]

    def open_positions(self, symbol, magic):
        mt5 = self.mt5
        found = mt5.positions_get(symbol=symbol) or []
        return [
            Position(
                id=p.identifier, symbol=p.symbol, side=1 if p.type == mt5.POSITION_TYPE_BUY else -1,
                lots=p.volume, open_price=p.price_open, stop_price=p.sl, open_time=self._to_utc(p.time),
            )
            for p in found if p.magic == magic
        ]

    def _send(self, request: dict) -> OrderResult:
        """filling mode を順に試す。"""
        mt5 = self.mt5
        last = "no attempt"
        for name in self.filling_modes:
            result = mt5.order_send({**request, "type_filling": getattr(mt5, f"ORDER_FILLING_{name}")})
            if result is None:
                return OrderResult(False, f"order_send が None: {mt5.last_error()}")
            if result.retcode == mt5.TRADE_RETCODE_DONE:
                return OrderResult(True, "done", fill_price=result.price, order_id=getattr(result, "order", None) or None)
            last = f"retcode={result.retcode} {result.comment}"
            if result.retcode != mt5.TRADE_RETCODE_INVALID_FILL:
                break
        return OrderResult(False, last)

    def market_order(self, symbol, side, lots, stop_price, comment, magic, deviation, tp_price=None):
        mt5 = self.mt5
        quote = self.quote(symbol)
        digits = mt5.symbol_info(symbol).digits
        request = {
            "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": lots,
            "type": mt5.ORDER_TYPE_BUY if side == 1 else mt5.ORDER_TYPE_SELL,
            "price": quote.ask if side == 1 else quote.bid, "sl": round(stop_price, digits),
            "deviation": deviation, "magic": magic, "comment": comment, "type_time": mt5.ORDER_TIME_GTC,
        }
        if tp_price is not None:
            request["tp"] = round(tp_price, digits)
        result = self._send(request)
        if result.ok:
            mine = self.open_positions(symbol, magic)
            if mine:
                result.position_id = max(mine, key=lambda p: p.open_time).id
        return result

    def _from_utc(self, ts: datetime) -> int:
        """UTC の時刻を、MT5 が期待する『サーバー時刻を UTC とみなした epoch』に直す。"""
        local = pd.Timestamp(ts).tz_convert(self.tz).tz_localize(None)
        return int((local - pd.Timestamp(0)).total_seconds())

    def place_limit_order(self, symbol, side, lots, level, stop_price, tp_price, expiry_utc, comment, magic):
        """指値（待機注文）。期限は broker 側の expiration で切れる。MT5 実機でしか検証できない。"""
        mt5 = self.mt5
        digits = mt5.symbol_info(symbol).digits
        request = {
            "action": mt5.TRADE_ACTION_PENDING, "symbol": symbol, "volume": lots,
            "type": mt5.ORDER_TYPE_BUY_LIMIT if side == 1 else mt5.ORDER_TYPE_SELL_LIMIT,
            "price": round(level, digits), "sl": round(stop_price, digits),
            "magic": magic, "comment": comment,
            "type_time": mt5.ORDER_TIME_SPECIFIED, "expiration": self._from_utc(expiry_utc),
        }
        if tp_price is not None:
            request["tp"] = round(tp_price, digits)
        return self._send(request)

    def pending_orders(self, symbol, magic):
        mt5 = self.mt5
        limit_types = {mt5.ORDER_TYPE_BUY_LIMIT: 1, mt5.ORDER_TYPE_SELL_LIMIT: -1}
        found = mt5.orders_get(symbol=symbol)
        if found is None:
            code, message = mt5.last_error()
            if code != 1:  # 1 = 成功（待機注文なし）。それ以外は取得失敗なので「消えた」と誤認しない
                raise RuntimeError(f"orders_get 失敗: {code} {message}")
            found = []
        return [
            PendingOrder(
                id=o.ticket, side=limit_types[o.type], level=o.price_open,
                expiry=self._to_utc(o.time_expiration) if o.time_expiration else None,
            )
            for o in found if o.magic == magic and o.type in limit_types
        ]

    def cancel_order(self, order_id):
        mt5 = self.mt5
        result = mt5.order_send({"action": mt5.TRADE_ACTION_REMOVE, "order": order_id})
        if result is None:
            return OrderResult(False, f"order_send が None: {mt5.last_error()}")
        if result.retcode == mt5.TRADE_RETCODE_DONE:
            return OrderResult(True, "done")
        return OrderResult(False, f"retcode={result.retcode} {result.comment}")

    def close_position(self, position, deviation):
        mt5 = self.mt5
        quote = self.quote(position.symbol)
        return self._send({
            "action": mt5.TRADE_ACTION_DEAL, "symbol": position.symbol, "volume": position.lots,
            "type": mt5.ORDER_TYPE_SELL if position.side == 1 else mt5.ORDER_TYPE_BUY,
            "position": position.id, "price": quote.bid if position.side == 1 else quote.ask,
            "deviation": deviation, "type_time": mt5.ORDER_TIME_GTC,
        })

    def move_stop(self, position, stop_price):
        """SL だけを動かす。TP は現在の値を送り直す（送らないと消える）。"""
        mt5 = self.mt5
        now = next((p for p in mt5.positions_get(symbol=position.symbol) or () if p.identifier == position.id), None)
        if now is None:
            return OrderResult(False, "position がない")
        result = mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "symbol": position.symbol, "position": position.id,
                                 "sl": round(stop_price, mt5.symbol_info(position.symbol).digits), "tp": now.tp})
        if result is None:
            return OrderResult(False, f"order_send が None: {mt5.last_error()}")
        return OrderResult(result.retcode == mt5.TRADE_RETCODE_DONE, f"retcode={result.retcode} {result.comment}")

    def closed_deal_summary(self, position_id):
        mt5 = self.mt5
        deals = mt5.history_deals_get(position=position_id)
        if not deals:
            return None
        ins = [d for d in deals if d.entry == mt5.DEAL_ENTRY_IN]
        outs = [d for d in deals if d.entry == mt5.DEAL_ENTRY_OUT]
        if not ins or not outs:
            return None
        out = outs[-1]
        reason = REASON_STOP if out.reason == mt5.DEAL_REASON_SL else REASON_TARGET if out.reason == mt5.DEAL_REASON_TP else REASON_MANUAL
        return DealSummary(
            entry_time=self._to_utc(ins[0].time), exit_time=self._to_utc(out.time),
            entry_price=ins[0].price, exit_price=out.price,
            profit=sum(d.profit for d in deals), swap=sum(d.swap for d in deals),
            commission=sum(d.commission + getattr(d, "fee", 0.0) for d in deals), exit_reason=reason,
        )
