from tools.strategy.news_drift import generate_news_drift_signals, load_release_schedule


def generate_signals(d1, h4, params):
    """d1 = H1（ATR）、h4 = M15（シグナル）。発表時刻は data/events/events.json。実装は tools/strategy/news_drift.py。"""
    return generate_news_drift_signals(d1, h4, params, load_release_schedule())
