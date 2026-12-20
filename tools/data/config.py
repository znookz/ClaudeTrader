import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MARKET_CONFIG_PATH = REPO_ROOT / "config" / "market.toml"


def load_market_config(path: Path = MARKET_CONFIG_PATH) -> dict:
    """market.toml を読み込む。"""
    with open(path, "rb") as f:
        return tomllib.load(f)


def data_dir(cfg: dict) -> Path:
    return REPO_ROOT / cfg["market"]["data_dir"]
