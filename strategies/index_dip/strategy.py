from tools.strategy.winrate import daily_dip


def generate_signals(d1, h4, params):
    """d1 = D1 (ไม่ใช้ แท่งวันสร้างจาก H1 ตามเวลาปิดนิวยอร์ก), h4 = H1 · โค้ดอยู่ใน tools/strategy/winrate.py"""
    return daily_dip(h4, params)
