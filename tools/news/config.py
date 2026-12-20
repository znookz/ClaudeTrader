import tomllib
from pathlib import Path

from tools.data.config import REPO_ROOT

EVENTS_CONFIG_PATH = REPO_ROOT / "config" / "events.toml"


def load_events_config(path: Path = EVENTS_CONFIG_PATH) -> dict:
    """events.toml を読み込む。"""
    with open(path, "rb") as f:
        return tomllib.load(f)
