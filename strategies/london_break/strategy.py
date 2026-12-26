from tools.strategy.monthly import london_break


def generate_signals(d1, h4, params):
    """h4 = แท่งสัญญาณ (d1 ไม่ใช้) · โค้ดอยู่ใน tools/strategy/monthly.py"""
    return london_break(h4, params)
