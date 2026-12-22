from tools.strategy.swing_break_sd import generate_swing_break_sd_signals


def generate_signals(d1, h4, params):
    """d1 = H1（トレンド）、h4 = M15（シグナル）。実装は tools/strategy/swing_break_sd.py。"""
    return generate_swing_break_sd_signals(d1, h4, params)
