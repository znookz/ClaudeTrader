"""เก็บ/อ่านแท่งจาก MT5 เป็นไฟล์สำหรับ backtest: `python -m handbook_bot.data`"""
import json
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .config import ROOT, load, to_ticks
from .detectors import Bar
from .engine import H1, H4, M5, M15
from .risk import ContractSpec

TIMEFRAMES = {"H4": H4, "H1": H1, "M15": M15, "M5": M5}


def to_bars(rows, tick: float, point: float) -> list[Bar]:
    """คอลัมน์ spread ของแท่งมีหน่วยเป็น point (ตรวจแล้ว: 200 point = 0.20 ตรงกับ ask − bid)"""
    k = point / tick
    return [Bar(int(r["time"]), to_ticks(r["open"], tick), to_ticks(r["high"], tick), to_ticks(r["low"], tick), to_ticks(r["close"], tick),
                round(int(r["spread"]) * k)) for r in rows]


def data_dir(cfg: dict) -> Path:
    return ROOT / cfg["backtest"]["data_dir"] / cfg["run"]["symbol"]


def fetch(cfg: dict) -> dict:
    from .mt5_adapter import MT5Client  # import ที่นี่เพื่อให้โมดูลกฎและ test ไม่ต้องมี MT5

    client = MT5Client(cfg)
    client.connect()
    out = data_dir(cfg)
    out.mkdir(parents=True, exist_ok=True)
    meta = {"symbol": cfg["run"]["symbol"], "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "maxbars": client.mt5.terminal_info().maxbars, "point": client.point, "spec": asdict(client.read_spec()), "timeframes": {}}
    for name in TIMEFRAMES:
        df = pd.DataFrame(client.raw_rates(name, 99999))[:-1]  # แท่ง index 0 ของ MT5 ยังไม่ปิด
        df = df[["time", "open", "high", "low", "close", "spread"]]
        df.to_parquet(out / f"{name}.parquet", index=False)
        meta["timeframes"][name] = {"bars": len(df), "from": int(df.time.iloc[0]), "to": int(df.time.iloc[-1])}
    client.shutdown()
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def load_history(cfg: dict) -> tuple[dict[str, list[Bar]], ContractSpec, dict]:
    d = data_dir(cfg)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    spec = ContractSpec(**meta["spec"])
    names = TIMEFRAMES if cfg["rules"]["m5_mode"] else [n for n in TIMEFRAMES if n != "M5"]
    bars = {n: to_bars(pd.read_parquet(d / f"{n}.parquet").to_dict("records"), spec.tick_size, meta["point"]) for n in names}
    return bars, spec, meta


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for tf, m in fetch(load())["timeframes"].items():
        a, b = (datetime.fromtimestamp(m[k], timezone.utc).strftime("%Y-%m-%d %H:%M") for k in ("from", "to"))
        print(f"{tf}: {m['bars']} แท่ง {a} → {b} (เวลา Server)")
