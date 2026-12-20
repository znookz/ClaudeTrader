from tools.strategy.smc import generate_choch_ob_signals


def generate_signals(d1, h4, params):
    """d1 = H1（HTF バイアス）、h4 = M15（シグナル）。実装は tools/strategy/smc.py。"""
    return generate_choch_ob_signals(d1, h4, params)
