from tools.strategy.swing_pullback import generate_swing_pullback_signals


def generate_signals(d1, h4, params):
    """d1 = H1（H4 もここから作る）、h4 = M15（シグナル）。実装は tools/strategy/swing_pullback.py。"""
    return generate_swing_pullback_signals(d1, h4, params)
