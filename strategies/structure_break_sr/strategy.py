from tools.strategy.structure_break import generate_structure_break_signals


def generate_signals(d1, h4, params):
    """structure_break と同じ入り方で、利確だけ次のスイング水準（params の chart_target）。実装は tools/strategy/structure_break.py。"""
    return generate_structure_break_signals(h4, params)
