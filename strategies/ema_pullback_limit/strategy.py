from tools.strategy.pullback import generate_pullback_signals


def generate_signals(d1, h4, params):
    """d1 = H1（方向）、h4 = M15（シグナル）。実装は tools/strategy/pullback.py。"""
    return generate_pullback_signals(d1, h4, params)
