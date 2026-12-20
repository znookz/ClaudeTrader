import tomllib
from pathlib import Path

from tools.data.config import REPO_ROOT

BACKTEST_CONFIG_PATH = REPO_ROOT / "config" / "backtest.toml"


def load_backtest_config(path: Path = BACKTEST_CONFIG_PATH) -> dict:
    """backtest.toml を読み込む。"""
    with open(path, "rb") as f:
        return tomllib.load(f)
