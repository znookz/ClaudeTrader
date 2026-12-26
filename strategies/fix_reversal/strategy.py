from tools.strategy.fixing import fix_reversal


def generate_signals(d1, h4, params):
    """h4 = M15 (d1 ไม่ใช้) · โค้ดอยู่ใน tools/strategy/fixing.py"""
    return fix_reversal(h4, params)
