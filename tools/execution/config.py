import tomllib
from dataclasses import dataclass
from pathlib import Path

from tools.data.config import REPO_ROOT

EXECUTION_CONFIG_PATH = REPO_ROOT / "config" / "execution.toml"


def load_execution_config(path: Path = EXECUTION_CONFIG_PATH) -> dict:
    """execution.toml を読み込む。"""
    with open(path, "rb") as f:
        return tomllib.load(f)


@dataclass(frozen=True)
class Paths:
    bot_state: Path
    trades_csv: Path
    event_log: Path
    halt_file: Path
    risk_state: Path
    events_json: Path
    backtests_dir: Path


def resolve_paths(exec_cfg: dict, risk_cfg: dict, backtest_cfg: dict) -> Paths:
    files = exec_cfg["files"]
    return Paths(
        bot_state=REPO_ROOT / files["bot_state"],
        trades_csv=REPO_ROOT / files["trades_csv"],
        event_log=REPO_ROOT / files["event_log"],
        halt_file=REPO_ROOT / files["halt_file"],
        risk_state=REPO_ROOT / risk_cfg["account"]["state_file"],
        events_json=REPO_ROOT / backtest_cfg["run"]["events_file"],
        backtests_dir=REPO_ROOT / backtest_cfg["run"]["report_dir"],
    )
