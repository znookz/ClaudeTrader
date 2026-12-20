"""smc_fvg の M15 チャート（SVG を埋め込んだ HTML）。FVG ゾーン、エントリー/SL/TP、トレードの入出を描く。

標準ライブラリ + pandas のみ（新しい依存を入れない）。
使い方: .venv\\Scripts\\python.exe -m tools.report.fvg_chart [--days 3] [--trades path.csv]
"""
import argparse
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from tools.data.config import REPO_ROOT, data_dir, load_market_config
from tools.data.store import load_bars
from tools.strategy.loader import load_params, load_strategy

STRATEGY = "smc_fvg"
SYMBOL = "XAUUSDm"
OUT_DIR = REPO_ROOT / "journal" / "charts"
GAP_RE = re.compile(r"ช่องว่าง ([\d.]+)-([\d.]+)")
W, H, PAD_L, PAD_R, PAD_T, PAD_B = 1500, 700, 70, 20, 20, 40
BAR_W = 5
UP, DOWN, ZONE_UP, ZONE_DOWN = "#1a9e6f", "#d9483b", "#1a9e6f", "#d9483b"


def _data_dir() -> Path:
    return data_dir(load_market_config())


def build(days: int, trades_csv: Path | None) -> Path:
    base = _data_dir()
    params = load_params(STRATEGY)
    tf = params["timeframes"]
    h1, m15 = load_bars(base, SYMBOL, tf["direction"]), load_bars(base, SYMBOL, tf["signal"])
    sig = load_strategy(STRATEGY).generate_signals(h1, m15, params)
    last = m15["time"].iloc[-1]
    start = last.normalize() - pd.Timedelta(days=days - 1)
    view = m15[m15["time"] >= start].reset_index(drop=True)
    sig = sig[sig["time"] >= start].reset_index(drop=True)
    n = len(view)
    lo, hi = view["low"].min(), view["high"].max()
    span = hi - lo
    lo, hi = lo - span * 0.03, hi + span * 0.03
    plot_w = n * BAR_W
    width = max(W, PAD_L + plot_w + PAD_R)

    def x(i: float) -> float:
        return PAD_L + i * BAR_W

    def y(p: float) -> float:
        return PAD_T + (hi - p) / (hi - lo) * (H - PAD_T - PAD_B)

    idx = {t: i for i, t in enumerate(view["time"])}
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{H}" font-family="sans-serif" font-size="11">',
           f'<rect width="{width}" height="{H}" fill="#fff"/>']
    for k in range(9):  # price grid
        p = lo + (hi - lo) * k / 8
        svg.append(f'<line x1="{PAD_L}" x2="{width - PAD_R}" y1="{y(p):.1f}" y2="{y(p):.1f}" stroke="#eee"/>'
                   f'<text x="4" y="{y(p) + 4:.1f}" fill="#666">{p:.1f}</text>')
    day = None
    for i, t in enumerate(view["time"]):  # day separators + labels
        if t.date() != day:
            day = t.date()
            svg.append(f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{PAD_T}" y2="{H - PAD_B}" stroke="#ccc" stroke-dasharray="4 3"/>'
                       f'<text x="{x(i) + 3:.1f}" y="{H - 22}" fill="#666">{t:%a %m-%d}</text>')
    for i in range(0, n, 8):
        svg.append(f'<text x="{x(i):.1f}" y="{H - 8}" fill="#999" font-size="9">{view["time"].iloc[i]:%H:%M}</text>')

    expiry = int(params["expiry_bars"])
    n_signals = 0
    for _, s in sig.iterrows():  # FVG zones + planned entry / SL / TP
        side = 1 if s["enter_long"] else -1 if s["enter_short"] else 0
        if not side or s["time"] not in idx:
            continue
        n_signals += 1
        i = idx[s["time"]]
        m = GAP_RE.search(s["entry_reason"])
        g_lo, g_hi = (float(m.group(1)), float(m.group(2))) if m else (s["entry_price"],) * 2
        end = min(i + expiry, n - 1)
        col = ZONE_UP if side == 1 else ZONE_DOWN
        svg.append(f'<rect x="{x(i - 2):.1f}" y="{y(g_hi):.1f}" width="{x(end) - x(i - 2):.1f}" height="{max(y(g_lo) - y(g_hi), 1):.1f}" '
                   f'fill="{col}" fill-opacity="0.18" stroke="{col}" stroke-opacity="0.5"/>')
        ep, sp = s["entry_price"], s["stop_price"]
        tp = ep + side * s["take_profit_distance"]
        for price, c, label in ((ep, "#1f5fbf", "entry"), (sp, "#b00020", "SL"), (tp, "#0a7d3b", "TP")):
            svg.append(f'<line x1="{x(i):.1f}" x2="{x(end):.1f}" y1="{y(price):.1f}" y2="{y(price):.1f}" stroke="{c}" stroke-dasharray="3 2"/>'
                       f'<text x="{x(end) + 2:.1f}" y="{y(price) + 3:.1f}" fill="{c}" font-size="9">{label} {price:.2f}</text>')

    for i, r in view.iterrows():  # candles
        c = UP if r["close"] >= r["open"] else DOWN
        cx = x(i) + BAR_W / 2
        svg.append(f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{y(r["high"]):.1f}" y2="{y(r["low"]):.1f}" stroke="{c}"/>'
                   f'<rect x="{x(i) + 0.5:.1f}" y="{y(max(r["open"], r["close"])):.1f}" width="{BAR_W - 1}" '
                   f'height="{max(abs(y(r["open"]) - y(r["close"])), 0.8):.1f}" fill="{c}"/>')

    n_trades = 0
    if trades_csv and trades_csv.exists():  # executed trades: entry ▲/▼, exit ✕
        tr = pd.read_csv(trades_csv, parse_dates=["entry_time", "exit_time"])
        tr = tr[(tr["entry_time"] >= start) & (tr.get("symbol", SYMBOL) == SYMBOL)]
        for _, t in tr.iterrows():
            if t["entry_time"] not in idx:
                continue
            n_trades += 1
            i = idx[t["entry_time"]]
            j = idx.get(t["exit_time"], n - 1)
            win = t["net_r"] > 0
            col = "#0a7d3b" if win else "#b00020"
            svg.append(f'<line x1="{x(i) + 2:.1f}" y1="{y(t["entry_price"]):.1f}" x2="{x(j) + 2:.1f}" y2="{y(t["exit_price"]):.1f}" stroke="{col}" stroke-width="2"/>'
                       f'<circle cx="{x(i) + 2:.1f}" cy="{y(t["entry_price"]):.1f}" r="4" fill="#1f5fbf"/>'
                       f'<circle cx="{x(j) + 2:.1f}" cy="{y(t["exit_price"]):.1f}" r="4" fill="{col}"/>'
                       f'<text x="{x(j) + 7:.1f}" y="{y(t["exit_price"]) - 6:.1f}" fill="{col}" font-size="10">{t["net_r"]:+.2f}R {t["exit_reason"]}</text>')
    svg.append("</svg>")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{STRATEGY}_{SYMBOL}_M15.html"
    html = f"""<!DOCTYPE html><html lang="th"><head><meta charset="utf-8"><title>{STRATEGY} {SYMBOL} M15</title>
<style>body{{font-family:sans-serif;margin:16px}}.box{{overflow-x:auto;border:1px solid #ddd}}.k span{{margin-right:16px}}</style></head><body>
<h2>{STRATEGY} · {SYMBOL} · M15 (ล่าสุด {days} วัน)</h2>
<p class="k"><span style="color:{ZONE_UP}">■ โซน FVG ขึ้น</span><span style="color:{ZONE_DOWN}">■ โซน FVG ลง</span>
<span style="color:#1f5fbf">-- entry (limit ครึ่งช่อง)</span><span style="color:#b00020">-- SL</span><span style="color:#0a7d3b">-- TP 2R</span>
<span>● เส้นหนา = ไม้ที่เข้าจริง/backtest (จุดน้ำเงิน = เข้า, จุดเขียว/แดง = ออก)</span></p>
<p>ข้อมูลถึง {last:%Y-%m-%d %H:%M} UTC · สัญญาณที่ผ่านตัวกรอง {n_signals} · ไม้ที่วาด {n_trades} ·
สร้างเมื่อ {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC · โซนคือสิ่งที่โค้ด smc_fvg มองเห็น ไม่ใช่ข้อมูลจาก MT5</p>
<div class="box">{''.join(svg)}</div></body></html>"""
    out.write_text(html, encoding="utf-8")
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--trades", type=Path, default=None, help="trades CSV (backtest or journal/trades.csv)")
    args = ap.parse_args(argv)
    print(build(args.days, args.trades))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
