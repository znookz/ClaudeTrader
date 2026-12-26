from tools.strategy.winrate import night_revert


def generate_signals(d1, h4, params):
    """h4 = M15 (d1 ไม่ใช้) · โค้ดอยู่ใน tools/strategy/winrate.py"""
    return night_revert(h4, params)
