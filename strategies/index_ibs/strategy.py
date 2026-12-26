from tools.strategy.winrate import index_ibs


def generate_signals(d1, h4, params):
    """h4 = H1 (d1 ไม่ใช้) · โค้ดอยู่ใน tools/strategy/winrate.py"""
    return index_ibs(h4, params)
