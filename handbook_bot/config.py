"""โหลด config/handbook_bot.toml และแปลงหน่วยดอลลาร์ของราคาเป็น tick จำนวนเต็ม"""
import tomllib
from dataclasses import dataclass
from datetime import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "handbook_bot.toml"
VARIANTS = ROOT / "config" / "handbook_variants.toml"
MODES = ("backtest", "dry_run", "demo")


@dataclass(frozen=True)
class Rules:
    """พารามิเตอร์ของกฎในหน่วย tick (เปรียบเทียบราคาเป็นจำนวนเต็มเสมอ)"""
    swing_n: int
    buffer: int
    min_rr: Decimal
    body_min: float
    tol: int
    max_wait: int
    range_min: int
    level_lookback: int
    h1_lookback: int
    m5_mode: bool = False
    enabled_setups: tuple[int, ...] = (1, 2, 3, 4, 5)
    n17: str = "zone"
    tp_rr: Decimal | None = None  # None = TP ตามตำรา · มีค่า = TP ห่างจาก Entry เป็นกี่เท่าของความเสี่ยง (ไม่ใช่กฎของตำรา)
    break_swing_n: int = 1  # Setup 7: จำนวนแท่งซ้าย/ขวาของ Swing
    gap_direction: str = "h4h1"  # Setup 6: "h4h1" | "h4" | "h4_bos" | "any"


def to_ticks(price: float, tick_size: float) -> int:
    return round(price / tick_size)


def load(path: Path = DEFAULT_CONFIG, variant: str = "", live: bool = False) -> dict:
    """variant = ชื่อตารางใน handbook_variants.toml ที่ทับค่าของ config หลัก · live = ใช้ [run].live_variant และตาราง live ของมัน"""
    cfg = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    if live:
        variant = cfg["run"]["live_variant"]
    if variant:
        table = tomllib.loads(VARIANTS.read_text(encoding="utf-8"))[variant]
        only_live = table.pop("live", None)
        if live and only_live is None:
            raise ValueError(f"{variant} ไม่มีตาราง live ใน handbook_variants.toml → รันสดไม่ได้")
        for part in (table, only_live if live else {}):
            for section, values in part.items():
                cfg[section].update(values)
    if cfg["run"]["mode"] not in MODES:
        raise ValueError(f"mode ต้องเป็นหนึ่งใน {MODES} (ไม่มีโหมด live)")
    if cfg["p5"]["mode"] not in ("close", "hold"):
        raise ValueError("p5.mode ต้องเป็น close หรือ hold")
    if cfg["rules"]["n17"] not in ("zone", "sweep"):
        raise ValueError("rules.n17 ต้องเป็น zone หรือ sweep")
    return cfg


def rules_from(cfg: dict, tick_size: float) -> Rules:
    r = cfg["rules"]
    return Rules(
        swing_n=r["swing_n"], buffer=to_ticks(r["buffer"], tick_size), min_rr=Decimal(str(r["min_rr"])),
        body_min=r["body_min"], tol=to_ticks(r["tol"], tick_size), max_wait=r["max_wait"], range_min=r["range_min"],
        level_lookback=r["level_lookback"], h1_lookback=r["h1_lookback"], m5_mode=r["m5_mode"],
        enabled_setups=tuple(r["enabled_setups"]), n17=r["n17"],
        tp_rr=Decimal(str(r["tp_rr"])) if "tp_rr" in r else None, gap_direction=r.get("gap_direction", "h4h1"),
        break_swing_n=r.get("break_swing_n", 1),
    )


def parse_hhmm(text: str) -> time:
    return time.fromisoformat(text)
