from tools.strategy.winrate import weekend_gap


def generate_signals(d1, h4, params):
    """d1 = H1 (ไม่ใช้), h4 = M15 · โค้ดอยู่ใน tools/strategy/winrate.py"""
    return weekend_gap(h4, params)
