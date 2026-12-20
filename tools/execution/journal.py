import csv
import json
from datetime import datetime, timezone
from pathlib import Path

# llm-docs/journal-schema.md と同じ列
TRADE_COLUMNS = [
    "entry_time", "exit_time", "side", "entry_price", "exit_price", "stop_distance", "net_r", "cost_r",
    "exit_reason", "entry_reason", "symbol", "strategy", "source", "context", "pnl",
]


def append_trade(path: Path, row: dict) -> None:
    """追記専用。ヘッダーは新規作成時のみ。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=TRADE_COLUMNS)
        if is_new:
            writer.writeheader()
        writer.writerow({c: row.get(c, "") for c in TRADE_COLUMNS})


def log_event(path: Path, event: str, **details) -> dict:
    """bot の判断を 1 行 JSON で追記する（承認・拒否理由・注文結果など）。"""
    record = {"time_utc": datetime.now(timezone.utc).isoformat(), "event": event, **details}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    return record


def load_json(path: Path, default: dict) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else dict(default)


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
