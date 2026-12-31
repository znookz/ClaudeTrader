"""กฎดูแลไม้หลังถึง TP2 (ผู้ใช้สั่ง 2026-12-29) ใช้ร่วมกันทั้งบอทสดและ replay

ขั้น 1: ถึง TP2        → SL มาที่ทุน (ราคาที่ได้จริง) และปิดไม้ถ้าย่อกลับมาถึง TP1
ขั้น 2: ถึง near_tp3   → SL มาที่ TP1 และปิดไม้ถ้าย่อกลับมาถึง TP2
ขั้นไม่ถอยหลัง · SL ที่โบรกเกอร์เป็นตัวกันไว้เผื่อบอทหลุดหรือราคากระโดดข้ามจุดปิด"""


def check(cfg: dict) -> None:
    targets, near = cfg["orders"]["targets"], cfg["exits"]["near_tp3"]
    if not targets[1] < near < targets[2]:
        raise SystemExit(f"[exits] near_tp3 = {near} ต้องอยู่ระหว่าง TP2 ({targets[1]}) กับ TP3 ({targets[2]})")
    if cfg["signal"]["same_side_after_tp2"] and not (cfg["exits"]["enabled"] and cfg["orders"]["target"] == 3):
        raise SystemExit("same_side_after_tp2 ต้องใช้กับ [exits] enabled = true และ target = 3 (บอทจำการถึง TP2 จากกฎนั้น)")


def level(cfg: dict, leg, distance: float) -> float:
    """ราคาที่ห่างจากราคาของสัญญาณ (ไม่ใช่ราคาที่ได้จริง) = เส้นเดียวกับบนกราฟ"""
    return leg.tp + leg.side * (distance - cfg["orders"]["targets"][2])


def stage_at(cfg: dict, leg, price: float) -> int:
    """ขั้นของไม้เมื่อราคาฝั่งปิดไปถึง price"""
    if not cfg["exits"]["enabled"] or leg.leg != "TP3":
        return 0
    reached = [level(cfg, leg, d) for d in (cfg["orders"]["targets"][1], cfg["exits"]["near_tp3"])]
    return max(leg.stage, sum(leg.side * (price - x) >= 0 for x in reached))


def protection(cfg: dict, leg) -> tuple[float, float | None]:
    """(SL, ราคาที่ย่อถึงแล้วปิดไม้) ของขั้นปัจจุบัน · ขั้น 0 = SL เดิม ไม่มีจุดปิด"""
    tp1, tp2, _ = cfg["orders"]["targets"]
    if leg.stage == 0:
        return leg.sl, None
    if leg.stage == 1:
        return leg.entry, level(cfg, leg, tp1)
    return level(cfg, leg, tp1), level(cfg, leg, tp2)


def at_risk(side: int, entry: float, stop: float) -> float:
    """ระยะที่ยังขาดทุนได้ (ดอลลาร์) · ไม่มี SL = ไม่จำกัด · SL ที่ทุนหรือดีกว่า = 0"""
    return max(side * (entry - stop), 0.0) if stop else float("inf")
