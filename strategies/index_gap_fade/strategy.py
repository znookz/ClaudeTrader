from tools.strategy.winrate import index_gap_fade


def generate_signals(d1, h4, params):
    """h4 = M15 (d1 ไม่ใช้) · โค้ดอยู่ใน tools/strategy/winrate.py"""
    return index_gap_fade(h4, params)
