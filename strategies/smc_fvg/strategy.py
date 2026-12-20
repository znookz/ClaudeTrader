from tools.strategy.smc import generate_fvg_signals


def generate_signals(d1, h4, params):
    """d1 = H1（HTF バイアス）、h4 = M15（シグナル）。実装は tools/strategy/smc.py。"""
    return generate_fvg_signals(d1, h4, params)
