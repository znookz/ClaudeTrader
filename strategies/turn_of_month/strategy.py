from tools.strategy.monthly import turn_of_month


def generate_signals(d1, h4, params):
    """h4 = แท่งสัญญาณ (d1 ไม่ใช้) · โค้ดอยู่ใน tools/strategy/monthly.py"""
    return turn_of_month(h4, params)
