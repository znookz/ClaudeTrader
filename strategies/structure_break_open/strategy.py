from tools.strategy.structure_break import generate_structure_break_signals


def generate_signals(d1, h4, params):
    """structure_break のうち、進行方向 2 日以内にスイング水準がない場合だけ入る。実装は tools/strategy/structure_break.py。"""
    return generate_structure_break_signals(h4, params)
