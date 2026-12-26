from tools.strategy.monthly import gold_night


def generate_signals(d1, h4, params):
    """h4 = แท่งสัญญาณ (d1 ไม่ใช้) · โค้ดอยู่ใน tools/strategy/monthly.py"""
    return gold_night(h4, params)
