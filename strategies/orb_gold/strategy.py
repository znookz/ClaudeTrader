from tools.strategy.orb import generate_orb_signals


def generate_signals(d1, h4, params):
    """d1 = H1（方向。ORB では使わない）、h4 = M15（シグナル）。実装は tools/strategy/orb.py。"""
    return generate_orb_signals(d1, h4, params)
