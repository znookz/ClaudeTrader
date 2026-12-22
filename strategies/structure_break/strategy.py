from tools.strategy.structure_break import generate_structure_break_signals


def generate_signals(d1, h4, params):
    """h4 = M15（シグナル）。d1（H1）は使わない。実装は tools/strategy/structure_break.py。"""
    return generate_structure_break_signals(h4, params)
