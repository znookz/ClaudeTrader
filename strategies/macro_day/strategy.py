from tools.news.macro_history import load_macro_history
from tools.strategy.macro_day import generate_macro_day_signals


def generate_signals(d1, h4, params):
    """d1 = H1（ATR）、h4 = M15（執行）。macro は data/macro/ の保存済み履歴。実装は tools/strategy/macro_day.py。"""
    return generate_macro_day_signals(d1, h4, params, load_macro_history())
