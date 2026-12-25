"""เก็บไม้ลง CSV และเขียนสรุปภาษาไทย"""
import csv
import io
import os
import statistics
from dataclasses import asdict, fields
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from .reader import Trade

COLUMNS = [f.name for f in fields(Trade)]
REASONS = {"sl": "โดน SL", "tp": "ถึง TP", "manual": "ปิดเอง", "stop_out": "โบรกเกอร์บังคับปิด", "other": "อื่น ๆ", "": "ยังเปิดอยู่"}


def write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """เขียนไฟล์ชั่วคราวก่อนแล้วสลับ ไฟล์เดิมไม่เสียถ้าหลุดกลางทาง"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding=encoding, newline="")
    os.replace(tmp, path)


def merge_csv(path: Path, trades: list[Trade]) -> list[dict]:
    """อัปเดตตาม (account, position_id) · แถวเก่าที่ MT5 ไม่มีแล้ว (เช่น รีเซ็ตบัญชี demo) ยังเก็บไว้"""
    rows = {}
    if path.exists():
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = {(x["account"], x["position_id"]): x for x in csv.DictReader(f)}
    before = dict(rows)
    for t in trades:
        rows[(t.account, str(t.position_id))] = {k: "" if v is None else str(v) for k, v in asdict(t).items()}
    merged = sorted(rows.values(), key=lambda x: (x["open_utc"], x["position_id"]))
    if rows != before or not path.exists():
        lines = [COLUMNS] + [[x[c] for c in COLUMNS] for x in merged]
        buf = io.StringIO()
        csv.writer(buf).writerows(lines)
        write_text(path, buf.getvalue(), "utf-8-sig")
    return merged


def _num(row: dict, key: str) -> float | None:
    return float(row[key]) if row[key] != "" else None


def _values(rows: list[dict], key: str) -> list[float]:
    return [v for v in (_num(x, key) for x in rows) if v is not None]


def render(rows: list[dict], alerts: list[str], limits: dict, cfg: dict, tz: str) -> str:
    """rows = แถวของบัญชีเดียว"""
    per_trade, total_limit = limits["risk_per_trade_pct"], limits["max_total_risk_pct"]
    out = ["# สมุดบันทึกไม้ที่เทรดเอง", ""]
    if alerts:
        out += ["## เตือนตอนนี้", *(f"- {a}" for a in alerts), ""]
    if not rows:
        return "\n".join(out + ["ยังไม่มีไม้ที่เทรดเองในบัญชีนี้"]) + "\n"
    closed = [x for x in rows if x["status"] == "closed"]
    r, net, risk, total = _values(closed, "r"), _values(closed, "net_usd"), _values(rows, "risk_pct"), _values(rows, "total_risk_pct")
    out += ["## ผลรวม", f"- ปิดแล้ว {len(closed)} ไม้ · เปิดอยู่ {len(rows) - len(closed)} ไม้"]
    if closed:
        out.append(f"- กำไร/ขาดทุนสุทธิ {sum(net):+,.2f} USD · ชนะ {sum(v > 0 for v in net)}/{len(net)} ไม้")
    if r:
        se = f" ± {statistics.stdev(r) / len(r) ** 0.5:.2f}" if len(r) > 1 else ""
        out.append(f"- รวม {sum(r):+.2f}R · เฉลี่ย {statistics.mean(r):+.2f}R{se} ต่อไม้ (จาก {len(r)} ไม้ที่รู้ความเสี่ยง)")
    if len(r) < len(closed):
        out.append(f"- คิด R ไม่ได้ {len(closed) - len(r)} ไม้ เพราะไม่รู้ SL ตอนเข้า")
    if len(r) < cfg["min_trades_to_judge"]:
        out.append(f"- ยังสรุปฝีมือไม่ได้ ควรมีอย่างน้อย {cfg['min_trades_to_judge']} ไม้")
    out += ["", "## ความเสี่ยงตอนเข้าไม้"]
    if risk:
        out += [f"- ต่อไม้: ค่ากลาง {statistics.median(risk):.2f}% · สูงสุด {max(risk):.2f}% · เกินเพดาน {per_trade:g}% = {sum(v > per_trade for v in risk)}/{len(risk)} ไม้",
                f"- รวมทุกไม้ที่เปิดพร้อมกัน: สูงสุด {max(total):.2f}% (เพดาน {total_limit:g}%)"]
    if len(risk) < len(rows):
        out.append(f"- ไม่รู้ความเสี่ยง {len(rows) - len(risk)} ไม้ (ยอดรวมจริงอาจสูงกว่านี้)")
    recent = rows[-cfg["recent_trades"]:][::-1]
    out += ["", f"## {len(recent)} ไม้ล่าสุด (เวลา {tz})", "| เปิด | ไม้ | เข้า | SL ตอนเข้า | ออก | เสี่ยง % | เสี่ยงรวม % | ผล USD | R | ปิดเพราะ |", "|" + "---|" * 10]
    for x in recent:
        when = pd.Timestamp(x["open_utc"], tz="UTC").tz_convert(ZoneInfo(tz))
        pct, money, rr, together = (_num(x, k) for k in ("risk_pct", "net_usd", "r", "total_risk_pct"))
        out.append(f"| {when:%m-%d %H:%M} | {x['side']} {x['lots']} {x['symbol']} | {x['entry']} | {x['initial_sl'] or 'ไม่รู้'} | {x['exit'] or '-'} | "
                   f"{'-' if pct is None else f'{pct:.2f}' + (' ⚠' if pct > per_trade else '')} | {'-' if together is None else f'{together:.2f}'} | "
                   f"{'-' if money is None else f'{money:+,.2f}'} | {'-' if rr is None else f'{rr:+.2f}'} | {REASONS[x['exit_reason']]} |")
    out += ["", "เสี่ยง % = เงินที่เสียถ้าโดน SL ตอนเข้า เทียบกับยอดเงิน (balance) ก่อนเข้าไม้ · R = ผลสุทธิ ÷ เงินที่เสี่ยง · เสี่ยงรวมนับเฉพาะไม้ที่เทรดเอง"]
    return "\n".join(out) + "\n"
