import importlib.util
import tomllib
from pathlib import Path
from types import ModuleType

from tools.analysis.config import load_analysis_config
from tools.backtest.config import load_backtest_config
from tools.data.config import REPO_ROOT, load_market_config

STRATEGIES_DIR = REPO_ROOT / "strategies"
STRATEGY_FILE = "strategy.py"
PARAMS_FILE = "params.toml"
PROFILE_INTRADAY = "intraday"


def load_strategy(name: str) -> ModuleType:
    """strategies/<name>/strategy.py を読み込む。generate_signals(d1, h4, params) を持つこと。"""
    path = STRATEGIES_DIR / name / STRATEGY_FILE
    if not path.exists():
        raise FileNotFoundError(f"strategy がない: {path}")
    spec = importlib.util.spec_from_file_location(f"strategies.{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "generate_signals"):
        raise AttributeError(f"{path} に generate_signals がない")
    return module


def load_params(name: str) -> dict:
    """strategy 固有の params.toml に、共有設定（trend / timeframes / timeframe_hours）を足して返す。"""
    with open(STRATEGIES_DIR / name / PARAMS_FILE, "rb") as f:
        params = tomllib.load(f)
    analysis = load_analysis_config()
    params.setdefault("trend", analysis["trend"])
    # strategy 側で [timeframes] を宣言すれば上書きできる（day trading は H1 / M15）
    params.setdefault("timeframes", analysis["timeframes"])
    params["timeframe_hours"] = load_market_config()["timeframe_hours"]
    if params.get("profile") == PROFILE_INTRADAY:  # swing 戦略の params_hash は intraday 設定に依存させない
        params.setdefault("intraday", load_backtest_config()["intraday"])
    return params
