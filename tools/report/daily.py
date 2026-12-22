"""trades CSV から日次レポート（Markdown）を作る。
各日: 何本エントリーしたか / 何本決済して損益はいくらか / なぜ入ったか。
実行: python -m tools.report.daily <trades.csv> [--date YYYY-MM-DD | --from D --to D] [--risk-pct N]
入力列は llm-docs/journal-schema.md を参照。"""
import argparse
import sys
import tomllib
from pathlib import Path

import pandas as pd

from tools.console import use_utf8_output
from tools.data.config import REPO_ROOT
from tools.risk.config import load_risk_config

REPORT_CONFIG_PATH = REPO_ROOT / "config" / "report.toml"
SIDE_LABEL = {1: "ซื้อ (Long)", -1: "ขาย (Short)"}
EXIT_LABEL = {"target": "ถึงเป้ากำไร", "flat": "ปิดตามเวลา/ก่อนข่าว", "time": "ครบเวลาถือ", "stop": "โดน stop", "signal": "สัญญาณออก", "end_of_data": "สิ้นสุดข้อมูล"}
TIME_COLUMNS = ["entry_time", "exit_time"]
REQUIRED_COLUMNS = ["entry_time", "exit_time", "side", "entry_price", "exit_price", "stop_distance",
                    "net_r", "cost_r", "exit_reason", "entry_reason"]


def load_report_config(path: Path = REPORT_CONFIG_PATH) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def load_trades(path: Path, tz: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"trades に必要な列がない: {missing}")
    for col in TIME_COLUMNS:
        df[col] = pd.to_datetime(df[col], utc=True).dt.tz_convert(tz)
    df["entry_day"] = df["entry_time"].dt.date
    df["exit_day"] = df["exit_time"].dt.date
    return df


def _price(p: float) -> str:
    return f"{p:.5f}".rstrip("0").rstrip(".")


def _signed(x: float, suffix: str = "") -> str:
    return f"{x:+.2f}{suffix}"


def _strategy_tag(t) -> str:
    return f"[{t['strategy']}] " if isinstance(t.get("strategy"), str) else ""


def render_by_strategy(trades: pd.DataFrame) -> str:
    """strategy ごとの成績表（複数の strategy を同時に動かしているときの比較用）。"""
    lines = ["## สรุปแยกตามกลยุทธ์\n", "| กลยุทธ์ | ไม้ที่ปิด | ชนะ | รวม R | เฉลี่ยต่อไม้ | เงินจริง |", "|---|---|---|---|---|---|"]
    for name, g in trades.groupby("strategy"):
        money = _signed(float(g["pnl"].sum())) if "pnl" in g.columns and g["pnl"].notna().any() else "-"
        lines.append(f"| {name} | {len(g)} | {int((g['net_r'] > 0).sum())} | {_signed(float(g['net_r'].sum()), 'R')} | {_signed(float(g['net_r'].mean()), 'R')} | {money} |")
    return "\n".join(lines) + "\n"


def render_day(trades: pd.DataFrame, day, risk_pct: float | None) -> str:
    opened = trades[trades["entry_day"] == day]
    closed = trades[trades["exit_day"] == day]
    realized_r = float(closed["net_r"].sum())
    wins, losses = int((closed["net_r"] > 0).sum()), int((closed["net_r"] <= 0).sum())

    head = f"## {day}\n\n- เปิดไม้ใหม่: **{len(opened)}** ไม้ | ปิดไม้: **{len(closed)}** ไม้ (ชนะ {wins} / แพ้ {losses})\n"
    head += f"- ผลที่ปิดวันนี้: **{_signed(realized_r, 'R')}**"
    if risk_pct is not None:
        head += f" (ประมาณ {_signed(realized_r * risk_pct, '%')} ของทุน เมื่อเสี่ยง {risk_pct:g}% ต่อไม้)"
    if "pnl" in closed.columns:
        head += f" | เงินจริง: {_signed(float(closed['pnl'].sum()))}"
    head += "\n"

    lines = [head]
    if len(opened):
        lines.append("### ไม้ที่เปิด\n")
        for n, (_, t) in enumerate(opened.iterrows(), 1):
            lines.append(
                f"{n}. {_strategy_tag(t)}{t['entry_time']:%H:%M} {SIDE_LABEL[int(t['side'])]} ที่ {_price(t['entry_price'])} "
                f"| stop ห่าง {_price(t['stop_distance'])}\n   - **เหตุผลที่เข้า:** {t['entry_reason']}"
            )
            if "context" in t and isinstance(t["context"], str) and t["context"]:
                lines.append(f"   - บริบทตลาด: {t['context']}")
        lines.append("")
    if len(closed):
        lines.append("### ไม้ที่ปิด\n")
        for n, (_, t) in enumerate(closed.iterrows(), 1):
            lines.append(
                f"{n}. {_strategy_tag(t)}{SIDE_LABEL[int(t['side'])]} เปิด {t['entry_time']:%Y-%m-%d %H:%M} ที่ {_price(t['entry_price'])} "
                f"→ ปิด {t['exit_time']:%H:%M} ที่ {_price(t['exit_price'])} ({EXIT_LABEL.get(t['exit_reason'], t['exit_reason'])}) "
                f"| **{_signed(t['net_r'], 'R')}** (ต้นทุน {t['cost_r']:.2f}R)"
            )
        lines.append("")
    if not len(opened) and not len(closed):
        lines.append("ไม่มีการเปิดหรือปิดไม้ในวันนี้\n")
    return "\n".join(lines)


def render_report(trades: pd.DataFrame, start, end, title: str, tz: str, risk_pct: float | None) -> str:
    days = sorted(set(trades["entry_day"]) | set(trades["exit_day"]))
    days = [d for d in days if start <= d <= end]
    out = [f"# {title}\n", f"หมายเหตุ: เวลาแสดงเป็นโซน {tz} | R = ผลต่อความเสี่ยงเริ่มต้น 1 หน่วย (ระยะ stop)\n"]
    if not days:
        out.append(f"ไม่มีไม้ในช่วง {start} ถึง {end}")
        return "\n".join(out)

    in_range = trades[trades["exit_day"].isin(days)]
    out.append(
        f"สรุปช่วง {days[0]} ถึง {days[-1]}: มี {len(days)} วันที่มีการเทรด | ไม้ที่ปิดทั้งหมด {len(in_range)} "
        f"| รวม {_signed(float(in_range['net_r'].sum()), 'R')}\n"
    )
    if "strategy" in in_range.columns and len(in_range):
        out.append(render_by_strategy(in_range))
    out += [render_day(trades, d, risk_pct) for d in days]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    use_utf8_output()
    p = argparse.ArgumentParser(description="trades CSV から日次レポートを作る")
    p.add_argument("trades_csv", type=Path)
    p.add_argument("--date", help="この日だけ (YYYY-MM-DD)")
    p.add_argument("--from", dest="start", help="開始日")
    p.add_argument("--to", dest="end", help="終了日")
    p.add_argument("--risk-pct", type=float, default=None, help="1 トレードのリスク%%。省略時は backtest.toml の値")
    args = p.parse_args(argv)

    cfg = load_report_config()["daily"]
    tz = cfg["display_timezone"]
    trades = load_trades(args.trades_csv, tz)
    risk_pct = args.risk_pct if args.risk_pct is not None else load_risk_config()["limits"]["risk_per_trade_pct"]

    start = pd.Timestamp(args.date or args.start).date() if (args.date or args.start) else min(trades["entry_day"])
    end = pd.Timestamp(args.date or args.end).date() if (args.date or args.end) else max(trades["exit_day"])
    meta = " / ".join(", ".join(sorted(trades[c].astype(str).unique())) for c in ("source", "symbol", "strategy") if c in trades.columns and len(trades))
    title = f"รายงานการเทรด {start}" + (f" ถึง {end}" if end != start else "") + (f" ({meta})" if meta else "")

    text = render_report(trades, start, end, title, tz, risk_pct)
    out_dir = REPO_ROOT / cfg["output_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{args.trades_csv.stem}_{start}_{end}.md"
    out_path.write_text(text, encoding="utf-8")
    print(text)
    print(f"\n(บันทึกที่ {out_path})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
