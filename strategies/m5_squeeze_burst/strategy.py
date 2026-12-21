from tools.strategy.scalp import generate_squeeze_burst


def generate_signals(d1, h4, params):
    """d1 = M15（未使用）、h4 = M5（シグナル）。実装は tools/strategy/scalp.py。"""
    return generate_squeeze_burst(d1, h4, params)
