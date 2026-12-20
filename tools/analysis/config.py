import tomllib
from pathlib import Path

from tools.data.config import REPO_ROOT

ANALYSIS_CONFIG_PATH = REPO_ROOT / "config" / "analysis.toml"


def load_analysis_config(path: Path = ANALYSIS_CONFIG_PATH) -> dict:
    """analysis.toml を読み込む。"""
    with open(path, "rb") as f:
        return tomllib.load(f)
