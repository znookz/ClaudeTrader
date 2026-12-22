from tools.strategy.swing_break import generate_swing_break_signals


def generate_signals(d1, h4, params):
    """d1 = H1（トレンド）、h4 = M15（シグナル）。実装は tools/strategy/swing_break.py。"""
    return generate_swing_break_signals(d1, h4, params)
