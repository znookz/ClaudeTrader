"""รายงาน backtest ภาษาไทย (หัวข้อ 12 ของ prompt): ตัวเลขและข้อจำกัดเท่านั้น ไม่มีคำชี้นำ"""
import csv
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone

from .config import ROOT

NAMES = {1: "1 Buy", 2: "2 Sell", 3: "3 Breakout", 4: "4 Retest", 5: "5 Reversal", 6: "6 FVG", 7: "7 ปิดทะลุ Swing"}
KINDS = {"a": "D9(ก)", "b": "D9(ข)", "fvg": "D10 FVG", "level": "ระดับ", "gap": "FVG ใด ๆ", "break": "Swing"}
SMALL_SAMPLE = 30


def ts(t: int) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M")


def stats(trades: list) -> dict:
    rs = [t.r for t in trades]
    n = len(rs)
    if not n:
        return {"n": 0}
    mean = sum(rs) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in rs) / (n - 1)) if n > 1 else 0.0
    gain, loss = sum(x for x in rs if x > 0), -sum(x for x in rs if x < 0)
    return {"n": n, "win": sum(x > 0 for x in rs) / n * 100, "sum_r": sum(rs), "avg_r": mean, "se": sd / math.sqrt(n),
            "pf": gain / loss if loss else math.inf, "money": sum(t.net for t in trades)}


def drawdowns(trades: list, balance: float) -> tuple[float, float, int]:
    """(Max DD %, Max DD หน่วย R, แพ้ติดกันมากสุด) จากออเดอร์ที่ปิดแล้ว"""
    eq = peak = balance
    cum = cpeak = dd = ddr = 0.0
    streak = worst = 0
    for t in trades:
        eq += t.net
        cum += t.r
        peak, cpeak = max(peak, eq), max(cpeak, cum)
        dd, ddr = max(dd, (peak - eq) / peak * 100), max(ddr, cpeak - cum)
        streak = streak + 1 if t.net < 0 else 0
        worst = max(worst, streak)
    return dd, ddr, worst


def table(title: str, groups: dict) -> list[str]:
    out = [f"### {title}", "", "| กลุ่ม | ออเดอร์ | ชนะ % | รวม R | เฉลี่ย R (± SE) | เงิน (USD) | หมายเหตุ |", "|---|---|---|---|---|---|---|"]
    for name, trades in groups.items():
        s = stats(trades)
        if not s["n"]:
            out.append(f"| {name} | 0 | – | – | – | – | ไม่มีออเดอร์ |")
            continue
        note = f"น้อยกว่า {SMALL_SAMPLE} ออเดอร์: สรุปไม่ได้" if s["n"] < SMALL_SAMPLE else ""
        out.append(f"| {name} | {s['n']} | {s['win']:.1f} | {s['sum_r']:+.2f} | {s['avg_r']:+.3f} ± {s['se']:.3f} | {s['money']:+.2f} | {note} |")
    return out + [""]


def group(trades: list, key) -> dict:
    g = defaultdict(list)
    for t in trades:
        g[key(t)].append(t)
    return dict(sorted(g.items()))


def write_report(res, bars, spec, meta, cfg, balance: float, news_on: bool, tag: str) -> str:
    out_dir = ROOT / cfg["backtest"]["report_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{cfg['run']['symbol']}_{'m5' if cfg['rules']['m5_mode'] else 'm15'}_{tag or int(balance)}"
    tr, k = res.trades, spec.tick_size
    s = stats(tr)
    dd, ddr, streak = drawdowns(tr, balance)
    p5 = f"(ก) ปิดบังคับ {cfg['p5']['close_time']}" if cfg["p5"]["mode"] == "close" else "(ข) ถือถึง SL/TP"
    L = [f"# Backtest handbook_bot — {cfg['run']['symbol']} ({stem})", "",
         "กฎ: ตำราบทที่ 12 (D1–D10, G1–G8, Setup 1–5, P1–P7) ค่าพารามิเตอร์เป็นค่าตัวอย่างของตำรา ไม่ได้ปรับให้เข้ากับข้อมูล" if "tp_rr" not in cfg["rules"]
         else f"**ไม่ใช่กฎของตำราทั้งหมด**: TP = {cfg['rules']['tp_rr']} เท่าของความเสี่ยง · Setup ที่เปิด {cfg['rules']['enabled_setups']} · กฎและเกณฑ์ตัดสินที่ล็อกไว้ก่อนทดสอบ: handbook_bot/VARIANTS.md", "",
         "## ข้อมูลและเงื่อนไข", "",
         f"- ช่วงที่ทดสอบ {ts(res.first_t)} ถึง {ts(res.last_t)} (เวลา Server = UTC) · {res.n_bars} แท่ง",
         f"- Balance เริ่มต้น {balance:,.2f} USD · ความเสี่ยง {cfg['risk']['risk_pct']} % ของ Balance ต้นวัน",
         f"- โหมด M5: {'ใช้' if cfg['rules']['m5_mode'] else 'ไม่ใช้'} · P5: {p5} · เปิดออเดอร์ได้ {cfg['filters']['session_start']}–{cfg['filters']['session_end']}",
         f"- ตัวกรองข่าว: {'ใช้ ' + '/'.join(cfg['filters']['news_event_types']) + ' (ปฏิทินของโปรเจกต์) ข่าวชนิดอื่นไม่ได้กรอง' if news_on else '**ไม่ได้กรองข่าว**'}",
         f"- ต้นทุน: Spread จากคอลัมน์ spread ของแต่ละแท่ง · Slippage {cfg['backtest']['slippage']} ต่อครั้ง · Commission {cfg['backtest']['commission_per_lot']} ต่อ Lot · Swap คิดเมื่อถือข้าม {cfg['backtest']['rollover_hour']}:00",
         f"- Max. bars in chart ของ terminal: {meta['maxbars']} (API ให้แท่งต่อครั้งไม่เกินราว 100,000)"]
    for name, seq in bars.items():
        sec = {"H4": 14400, "H1": 3600, "M15": 900, "M5": 300}[name]
        gaps = [(b.t - a.t) for a, b in zip(seq, seq[1:]) if b.t - a.t > sec]
        mid = sum(1 for a, b in zip(seq, seq[1:]) if b.t - a.t > sec and (b.t - 1) // 86400 == a.t // 86400 and not 20 <= (a.t // 3600) % 24)
        L.append(f"- {name}: {len(seq)} แท่ง ตั้งแต่ {ts(seq[0].t)} · ช่องว่าง {len(gaps)} จุด (ระหว่างวัน {mid} จุด) ยาวสุด {max(gaps, default=0) / 3600:.0f} ชม.")
    L += ["", "## ผลรวม", ""]
    if s["n"]:
        L += [f"- ออเดอร์ {s['n']} · ชนะ {s['win']:.1f} % · ผลรวม {s['sum_r']:+.2f} R ({s['money']:+,.2f} USD) · เฉลี่ย {s['avg_r']:+.3f} R ต่อออเดอร์ (SE {s['se']:.3f})",
              f"- Profit factor (R) {s['pf']:.2f} · Maximum Drawdown {dd:.1f} % / {ddr:.1f} R · แพ้ติดกันมากสุด {streak} ครั้ง",
              f"- ต้นทุนรวม: Spread {sum(t.spread_cost for t in tr):,.2f} · Slippage {sum(t.slip_cost for t in tr):,.2f} · Commission {sum(t.commission for t in tr):,.2f} · Swap {sum(t.swap for t in tr):+,.2f} USD"
              f" (Spread + Slippage เฉลี่ย {sum((t.spread_cost + t.slip_cost) / t.plan.risk_money for t in tr) / s['n']:.3f} R ต่อออเดอร์)",
              f"- ทางจบ: {', '.join(f'{a} {b}' for a, b in sorted(Counter(t.reason for t in tr).items()))}", ""]
    else:
        L += ["- ไม่มีออเดอร์", ""]
    L += table("แยกตาม Setup", {NAMES[i]: [t for t in tr if t.plan.setup == i] for i in NAMES})
    L += table("แยกตามฝั่ง", {n: [t for t in tr if t.plan.dir == d] for n, d in (("Buy", 1), ("Sell", -1))})
    L += table("แยกตามชนิดโซน", {KINDS[z]: v for z, v in group(tr, lambda t: t.plan.zone_kind).items()})
    L += table("แยกตามปี", {str(y): v for y, v in group(tr, lambda t: ts(t.open_t)[:4]).items()})
    L += table("แยกตามช่วงเวลาที่เปิด (UTC, ไทย = +7) — บรรยายข้อมูลชุดนี้ การเลือกตัดช่วงเวลาจากตารางนี้ต้องทดสอบกับข้อมูลใหม่",
               {f"{h:02d}:00–{h + 4:02d}:00": v for h, v in group(tr, lambda t: (t.open_t % 86400) // 14400 * 4).items()})
    L += ["## สัญญาณที่ครบเงื่อนไขกราฟ", "", "| Setup | เปิด | ไม่ผ่าน G4 | ไม่ผ่าน G8 | อื่น |", "|---|---|---|---|---|"]
    for i, n in NAMES.items():
        g = [res.events_by_setup[(i, x)] for x in ("OPENED", "G4", "G8", "OTHER")]
        L.append(f"| {n} | " + " | ".join(map(str, g)) + " |")
    L += ["", "## แผนที่ไม่เข้า/ยกเลิก แยกตามรหัส", "", "| รหัส | ครั้ง |", "|---|---|"]
    L += [f"| {c} | {n} |" for (kd, c), n in sorted(res.events.items(), key=lambda x: -x[1]) if kd == "cancel"]
    L += ["", "## โซน/ระดับที่ใช้แล้วหรือเลิกใช้โดยไม่มีออเดอร์", "", "| เหตุ | ครั้ง |", "|---|---|"]
    L += [f"| {c} | {n} |" for (kd, c), n in sorted(res.events.items(), key=lambda x: -x[1]) if kd in ("used", "zone") and not c.startswith("ระดับ:")]
    n17 = sum(n for (_, c), n in res.events.items() if c.startswith("N17"))
    L += ["", f"กรณี N17 เกิด {n17} ครั้ง (ตั้งค่า n17 = \"{cfg['rules']['n17']}\")", "",
          "## คำเตือน", "",
          f"1. ขนาดตัวอย่าง: ตำราให้เก็บอย่างน้อยหลายสิบตัวอย่างต่อ Setup ก่อนสรุปอะไร กลุ่มที่น้อยกว่า {SMALL_SAMPLE} ออเดอร์สรุปไม่ได้",
          "2. Overfitting: ไม่มีการปรับพารามิเตอร์ ข้อมูลทองชุดนี้ถูกใช้ทดสอบกฎชุดอื่นของโปรเจกต์มาแล้วอย่างน้อย 25 แบบ",
          "3. ผลในอดีตไม่รับประกันผลในอนาคต และแท่ง M15 ไม่บอกลำดับราคาภายในแท่ง (SL กับ TP ในแท่งเดียวกันนับเป็น SL)",
          "4. A15: ราคาเปิดกระโดดข้าม SL ปิดที่ราคาเปิด · ข้าม TP ปิดที่ TP · ปิดตามเวลาที่ราคาเปิดของแท่งแรกที่ถึงเวลา · A16: ผลคิดจากยอดสุทธิรวมต้นทุน",
          "5. กรณีขอบที่ตำราไม่ได้กำหนดและโปรแกรมเลือกเอง ดู handbook_bot/README.md หัวข้อ \"ข้อสมมติ\"", "",
          "## พารามิเตอร์ทั้งชุด", "", "```json", json.dumps({"config": cfg, "spec": meta["spec"], "news": news_on}, ensure_ascii=False, indent=1), "```", ""]
    (out_dir / f"{stem}.md").write_text("\n".join(L), encoding="utf-8", newline="\n")
    with open(out_dir / f"{stem}_trades.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["เปิด", "ปิด", "Setup", "ฝั่ง", "โซน", "Entry แผน", "Entry จริง", "SL", "TP", "Lot", "RR แผน", "ออก", "ทางจบ", "ผล (R)", "ผล (USD)", "Spread", "Balance", "แผน"])
        bal = balance
        for t in tr:
            bal += t.net
            p = t.plan
            w.writerow([ts(t.open_t), ts(t.close_t), p.setup, "Buy" if p.dir > 0 else "Sell", KINDS[p.zone_kind], round(p.entry * k, 3), round(t.fill * k, 3), round(p.sl * k, 3),
                        round(p.tp * k, 3), p.lot, round(p.rr, 2), round(t.exit * k, 3), t.reason, round(t.r, 3), round(t.net, 2), round(p.spread * k, 3), round(bal, 2), p.plan_id])
    with open(out_dir / f"{stem}_signals.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["เวลาแท่งยืนยันปิด", "Setup", "ฝั่ง", "โซน", "ผล", "รหัส", "รายละเอียด", "แผน"])
        for d in res.decisions:
            w.writerow([ts(d["t"]), d["setup"], "Buy" if d["dir"] > 0 else "Sell", KINDS[d["zone"]], d["status"], " · ".join(d["codes"]), d["text"], d["plan"]])
    head = f"{s['n']} ออเดอร์" + (f" ชนะ {s['win']:.1f}% รวม {s['sum_r']:+.2f}R เฉลี่ย {s['avg_r']:+.3f}±{s['se']:.3f}R PF {s['pf']:.2f} DD {dd:.1f}%" if s["n"] else "")
    return f"{head}\n→ {(out_dir / stem).relative_to(ROOT)}.md"
