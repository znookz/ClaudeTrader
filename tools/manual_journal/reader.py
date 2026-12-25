"""อ่านไม้ที่เทรดเองจาก MT5 แล้วคำนวณความเสี่ยงและ R

อ่านอย่างเดียว: ใช้เฉพาะ account_info, positions_get, history_*_get และ order_calc_profit (เครื่องคิดเลขของ MT5 ไม่ส่งอะไร)"""
import hashlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

from tools.data.timeutil import server_time_to_utc

HISTORY_START = datetime(2000, 1, 1, tzinfo=timezone.utc)
VOLUME_EPS = 1e-6


class ReadError(RuntimeError):
    pass


@dataclass
class Trade:
    account: str  # รหัสย่อ ไม่ใช่เลขบัญชี
    position_id: int
    status: str  # open / closed
    symbol: str
    side: str
    lots: float
    open_utc: str
    entry: float
    initial_sl: float | None
    sl_source: str  # order = SL ในคำสั่งเปิด, watch = SL แรกที่โปรแกรมเห็น, "" = ไม่รู้
    close_utc: str
    exit: float | None
    exit_reason: str
    net_usd: float | None  # รวม commission, swap, fee
    balance_at_entry: float
    risk_usd: float | None
    risk_pct: float | None
    total_risk_pct: float | None  # รวมไม้มือทุกไม้ที่เปิดอยู่ ณ ตอนเข้าไม้นี้
    r: float | None


@dataclass
class LivePosition:
    id: int
    symbol: str
    side: str
    lots: float
    entry: float
    sl: float
    risk_usd: float | None  # ถ้าโดน SL ปัจจุบัน · None = ไม่มี SL หรือคำนวณไม่ได้
    risk_pct: float | None


def _need(mt5, value, what: str):
    if value is None:
        raise ReadError(f"{what}: {mt5.last_error()}")
    return value


def account_key(account) -> str:
    return hashlib.sha256(f"{account.server}|{account.login}".encode()).hexdigest()[:16]


def _net(deal) -> float:
    return deal.profit + deal.commission + deal.swap + deal.fee


def loss_at(mt5, symbol: str, is_buy: bool, lots: float, entry: float, sl: float) -> float | None:
    """เงินที่เสียถ้าราคาถึง SL (0 = SL อยู่ฝั่งกำไรแล้ว)"""
    if not sl:
        return None
    result = mt5.order_calc_profit(mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL, symbol, lots, entry, sl)
    return None if result is None else max(0.0, -result)


def live_positions(mt5, magic: int) -> list[LivePosition]:
    balance = _need(mt5, mt5.account_info(), "account_info").balance
    out = []
    for p in _need(mt5, mt5.positions_get(), "positions_get"):
        if p.magic != magic:
            continue
        buy = p.type == mt5.POSITION_TYPE_BUY
        risk = loss_at(mt5, p.symbol, buy, p.volume, p.price_open, p.sl)
        out.append(LivePosition(p.identifier, p.symbol, "BUY" if buy else "SELL", p.volume, p.price_open, p.sl, risk,
                                None if risk is None or balance <= 0 else risk / balance * 100))
    return out


def _exit_reason(mt5, deal) -> str:
    return {mt5.DEAL_REASON_SL: "sl", mt5.DEAL_REASON_TP: "tp", mt5.DEAL_REASON_SO: "stop_out", mt5.DEAL_REASON_CLIENT: "manual",
            mt5.DEAL_REASON_MOBILE: "manual", mt5.DEAL_REASON_WEB: "manual"}.get(deal.reason, "other")


def _average(deals) -> float:
    return sum(d.price * d.volume for d in deals) / sum(d.volume for d in deals)


def read_trades(mt5, magic: int, first_sl: dict[str, float], server_timezone: str, now: datetime) -> list[Trade]:
    """ไม้มือทั้งหมดในประวัติของบัญชีที่ login อยู่ เรียงตามเวลาเปิด · first_sl = SL แรกที่ watch เห็น (คีย์ = position id)"""
    account = _need(mt5, mt5.account_info(), "account_info")
    end = now + timedelta(days=2)  # เผื่อเวลา server เร็วกว่า UTC
    deals = _need(mt5, mt5.history_deals_get(HISTORY_START, end), "history_deals_get")
    order_sl = {o.ticket: o.sl for o in _need(mt5, mt5.history_orders_get(HISTORY_START, end), "history_orders_get")}
    key = account_key(account)

    by_position = defaultdict(list)
    for d in sorted(deals, key=lambda d: (d.time_msc, d.ticket)):
        if d.type in (mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL):
            by_position[d.position_id].append(d)

    def utc(deal) -> pd.Timestamp:
        return server_time_to_utc(pd.Series([deal.time]), server_timezone).iloc[0]

    trades, spans = [], []
    for pid, group in by_position.items():
        first = group[0]
        if first.entry != mt5.DEAL_ENTRY_IN or first.magic != magic:
            continue
        ins = [d for d in group if d.entry == mt5.DEAL_ENTRY_IN]
        outs = [d for d in group if d.entry != mt5.DEAL_ENTRY_IN]
        reversed_ = any(d.entry == mt5.DEAL_ENTRY_INOUT for d in group)  # บัญชี netting กลับทิศ: ความเสี่ยงเดิมใช้ไม่ได้
        lots, entry, buy = sum(d.volume for d in ins), _average(ins), first.type == mt5.DEAL_TYPE_BUY
        closed = bool(outs) and sum(d.volume for d in outs) >= lots - VOLUME_EPS
        sl, source = order_sl.get(first.order) or 0.0, "order"
        if not sl:
            sl, source = first_sl.get(str(pid), 0.0), "watch"
        risk = None if reversed_ else loss_at(mt5, first.symbol, buy, lots, entry, sl)
        start = (first.time_msc, first.ticket)
        # ยอดเงินก่อนเข้าไม้ = ยอดปัจจุบัน ลบทุกรายการ (รวมฝาก/ถอนและไม้ของบอท) ตั้งแต่ไม้นี้เป็นต้นมา
        balance = account.balance - sum(_net(d) for d in deals if (d.time_msc, d.ticket) >= start)
        net = sum(map(_net, group)) if closed else None
        trades.append(Trade(
            account=key, position_id=pid, status="closed" if closed else "open", symbol=first.symbol, side="BUY" if buy else "SELL",
            lots=round(lots, 8), open_utc=f"{utc(first):%Y-%m-%d %H:%M:%S}", entry=round(entry, 6),
            initial_sl=sl or None, sl_source=source if sl else "",
            close_utc=f"{utc(outs[-1]):%Y-%m-%d %H:%M:%S}" if closed else "", exit=round(_average(outs), 6) if closed else None,
            exit_reason=_exit_reason(mt5, outs[-1]) if closed else "", net_usd=None if net is None else round(net, 2),
            balance_at_entry=round(balance, 2), risk_usd=None if risk is None else round(risk, 2),
            risk_pct=round(risk / balance * 100, 3) if risk is not None and balance > 0 else None, total_risk_pct=None,
            r=round(net / risk, 3) if net is not None and risk else None))
        spans.append((start, (outs[-1].time_msc, outs[-1].ticket) if closed else None))

    for t, (start, _) in zip(trades, spans):
        together = [o.risk_usd for o, (s, e) in zip(trades, spans) if s <= start and (e is None or e > start) and o.risk_usd is not None]
        if together and t.balance_at_entry > 0:
            t.total_risk_pct = round(sum(together) / t.balance_at_entry * 100, 3)
    return sorted(trades, key=lambda t: (t.open_utc, t.position_id))
