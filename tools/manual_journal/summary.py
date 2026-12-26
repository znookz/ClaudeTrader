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

ON_TIME, LATE = "ก่อนปิดไม้", "หลังปิดไม้"
NOTE_COLUMNS = ["setup", "note", "note_timing"]
COLUMNS = [f.name for f in fields(Trade)] + NOTE_COLUMNS
REASONS = {"sl": "โดน SL", "tp": "ถึง TP", "manual": "ปิดเอง", "stop_out": "โบรกเกอร์บังคับปิด", "other": "อื่น ๆ", "": "ยังเปิดอยู่"}


def write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """เขียนไฟล์ชั่วคราวก่อนแล้วสลับ ไฟล์เดิมไม่เสียถ้าหลุดกลางทาง"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding=encoding, newline="")
    os.replace(tmp, path)


def _note_fields(entry: dict | None) -> dict:
    if not entry or not entry["setup"]:
        return dict.fromkeys(NOTE_COLUMNS, "")
    return {"setup": entry["setup"], "note": entry["note"], "note_timing": ON_TIME if entry["while_open"] else LATE}


def merge_csv(path: Path, trades: list[Trade], note_of=lambda account, position_id: None) -> list[dict]:
    """อัปเดตตาม (account, position_id) · แถวเก่าที่ MT5 ไม่มีแล้ว (เช่น รีเซ็ตบัญชี demo) ยังเก็บไว้"""
    rows, header = {}, None
    if path.exists():
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            rows, header = {(x["account"], x["position_id"]): {c: x.get(c) or "" for c in COLUMNS} for x in reader}, reader.fieldnames
    before = dict(rows)
    for t in trades:
        rows[(t.account, str(t.position_id))] = {
            **{k: "" if v is None else str(v) for k, v in asdict(t).items()}, **_note_fields(note_of(t.account, t.position_id))}
    merged = sorted(rows.values(), key=lambda x: (x["open_utc"], x["position_id"]))
    if rows != before or header != COLUMNS:
        lines = [COLUMNS] + [[x[c] for c in COLUMNS] for x in merged]
        buf = io.StringIO()
        csv.writer(buf).writerows(lines)
        write_text(path, buf.getvalue(), "utf-8-sig")
    return merged


def _num(row: dict, key: str) -> float | None:
    return float(row[key]) if row[key] != "" else None


def _values(rows: list[dict], key: str) -> list[float]:
    return [v for v in (_num(x, key) for x in rows) if v is not None]


def _group_table(head: str, key: str, rows: list[dict], cfg: dict) -> list[str]:
    """ตารางผลแยกกลุ่มตามคอลัมน์ key เรียงจากกลุ่มที่มีไม้มากที่สุด"""
    groups = {}
    for x in rows:
        groups.setdefault(x[key], []).append(x)
    out = [f"| {head} | ไม้ | ชนะ | ผล USD | เฉลี่ย R | ไม้ที่รู้ R | |", "|" + "---|" * 7]
    for name, group in sorted(groups.items(), key=lambda g: (-len(g[1]), g[0])):
        net, r = _values(group, "net_usd"), _values(group, "r")
        se = f" ± {statistics.stdev(r) / len(r) ** 0.5:.2f}" if len(r) > 1 else ""
        out.append(f"| {_cell(name)} | {len(group)} | {sum(v > 0 for v in net) / len(net):.0%} | {sum(net):+,.2f} | {f'{statistics.mean(r):+.2f}{se}' if r else '-'} | "
                   f"{len(r)} | {'น้อยเกินไป' if len(r) < cfg['min_trades_per_setup'] else ''} |")
    return out


def render_symbols(closed: list[dict], cfg: dict) -> list[str]:
    """ผลแยกตามตลาด · นับทุกไม้ที่ปิดแล้ว เพราะตลาดรู้ตั้งแต่เปิดไม้ ไม่ขึ้นกับเหตุผลที่จด"""
    if not closed:
        return []
    out = ["", "## ผลแยกตามตลาด (ไม้ที่ปิดแล้ว)", *_group_table("ตลาด", "symbol", closed, cfg)]
    if len({x["symbol"] for x in closed}) > 1:
        out += ["", "ขนาดไม้ต่างกันทำให้ผล USD เทียบกันตรง ๆ ไม่ได้ ให้ดูเฉลี่ย R · ตลาดที่ดูดีอาจดีเพราะบังเอิญ"]
    return out


def render_setups(closed: list[dict], cfg: dict) -> list[str]:
    """ผลแยกตามท่า · นับเฉพาะไม้ที่จดเหตุผลก่อนปิด เพราะเหตุผลที่จดหลังรู้ผลแล้วเอนเอียง"""
    on_time = [x for x in closed if x["note_timing"] == ON_TIME]
    late, missing = sum(x["note_timing"] == LATE for x in closed), sum(not x["setup"] for x in closed)
    out = ["", "## ผลแยกตามท่า (ไม้ที่ปิดแล้ว)"]
    if on_time:
        out += _group_table("ท่า", "setup", on_time, cfg)
        out += ["", "ดูหลายท่าพร้อมกัน บางท่าจะดูดีเพราะบังเอิญ ใช้เป็นเบาะแส ไม่ใช่ข้อสรุป"]
    else:
        out.append("- ยังไม่มีไม้ที่จดเหตุผลไว้ก่อนปิด")
    if late:
        out.append(f"- ไม่นับ {late} ไม้ที่จดเหตุผลหลังปิดไม้แล้ว")
    if missing:
        out.append(f"- ยังไม่มีเหตุผล {missing} ไม้")
    return out


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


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
    out += render_symbols(closed, cfg)
    out += render_setups(closed, cfg)
    recent = rows[-cfg["recent_trades"]:][::-1]
    out += ["", f"## {len(recent)} ไม้ล่าสุด (เวลา {tz})", "| เปิด | ไม้ | เข้า | SL ตอนเข้า | ออก | เสี่ยง % | เสี่ยงรวม % | ผล USD | R | ปิดเพราะ | ท่า | จด |", "|" + "---|" * 12]
    for x in recent:
        when = pd.Timestamp(x["open_utc"], tz="UTC").tz_convert(ZoneInfo(tz))
        pct, money, rr, together = (_num(x, k) for k in ("risk_pct", "net_usd", "r", "total_risk_pct"))
        out.append(f"| {when:%m-%d %H:%M} | {x['side']} {x['lots']} {x['symbol']} | {x['entry']} | {x['initial_sl'] or 'ไม่รู้'} | {x['exit'] or '-'} | "
                   f"{'-' if pct is None else f'{pct:.2f}' + (' ⚠' if pct > per_trade else '')} | {'-' if together is None else f'{together:.2f}'} | "
                   f"{'-' if money is None else f'{money:+,.2f}'} | {'-' if rr is None else f'{rr:+.2f}'} | {REASONS[x['exit_reason']]} | {_cell(x['setup']) or '-'} | {_cell(x['note']) or '-'} |")
    out += ["", "เสี่ยง % = เงินที่เสียถ้าโดน SL ตอนเข้า เทียบกับยอดเงิน (balance) ก่อนเข้าไม้ · R = ผลสุทธิ ÷ เงินที่เสี่ยง · เสี่ยงรวมนับเฉพาะไม้ที่เทรดเอง"]
    return "\n".join(out) + "\n"
