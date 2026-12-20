import tomllib
from pathlib import Path

from tools.data.config import REPO_ROOT

RISK_CONFIG_PATH = REPO_ROOT / "config" / "risk.toml"


def load_risk_config(path: Path = RISK_CONFIG_PATH) -> dict:
    """risk.toml を読み込む。"""
    with open(path, "rb") as f:
        return tomllib.load(f)
