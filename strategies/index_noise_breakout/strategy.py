from tools.strategy.monthly import index_noise_breakout


def generate_signals(d1, h4, params):
    """h4 = แท่งสัญญาณ (d1 ไม่ใช้) · โค้ดอยู่ใน tools/strategy/monthly.py"""
    return index_noise_breakout(h4, params)
