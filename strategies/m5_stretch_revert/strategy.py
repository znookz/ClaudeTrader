from tools.strategy.scalp import generate_stretch_revert


def generate_signals(d1, h4, params):
    """d1 = M15（未使用）、h4 = M5（シグナル）。実装は tools/strategy/scalp.py。"""
    return generate_stretch_revert(d1, h4, params)
