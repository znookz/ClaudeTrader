from tools.strategy.swing_break import generate_swing_break_signals


def generate_signals(d1, h4, params):
    """swing_break without the H1 trend filter. Implementation: tools/strategy/swing_break.py."""
    return generate_swing_break_signals(d1, h4, params)
