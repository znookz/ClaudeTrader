from tools.strategy.smc import generate_fvg_signals


def generate_signals(d1, h4, params):
    """smc_fvg と同じ実装。違いは params.toml の [intraday] session_start_utc だけ。"""
    return generate_fvg_signals(d1, h4, params)
