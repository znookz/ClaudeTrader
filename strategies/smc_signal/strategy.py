from tools.strategy.smc import generate_signal_program


def generate_signals(d1, h4, params):
    """d1 = H1（トレンド）、h4 = M15（シグナル）。実装は tools/strategy/smc.py の generate_signal_program。"""
    return generate_signal_program(d1, h4, params)
