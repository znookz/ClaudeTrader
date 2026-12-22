from tools.strategy.smc import generate_signal_program


def generate_signals(d1, h4, params):
    """smc_signal と同じ実装。違いは params.toml の [intraday] session_start_utc だけ。"""
    return generate_signal_program(d1, h4, params)
