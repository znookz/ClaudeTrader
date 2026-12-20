"""bot を動かす前の安全ゲート。1 つでも満たさなければ ExecutionBlocked。"""
import json
from pathlib import Path

MODE_DEMO = "demo"
MODE_LIVE = "live"
STATUS_PASS = "CRITERIA_MET"


class ExecutionBlocked(Exception):
    """実行してはいけない状態。メッセージに理由を書く。"""


def check_mode(exec_cfg: dict, env_mode: str | None, account_is_demo: bool) -> str:
    """config・.env・実口座の種類がすべて一致していることを確認し、mode を返す。"""
    mode = exec_cfg["mode"]["mode"]
    if mode not in (MODE_DEMO, MODE_LIVE):
        raise ExecutionBlocked(f"不明な mode: {mode!r}")
    if env_mode != mode:
        raise ExecutionBlocked(f"config の mode={mode!r} と .env の TRADING_MODE={env_mode!r} が一致しない")
    if mode == MODE_DEMO and not account_is_demo:
        raise ExecutionBlocked("mode=demo だが接続先が demo 口座ではない。停止")
    if mode == MODE_LIVE:
        if not exec_cfg["live"]["enabled"]:
            raise ExecutionBlocked("live は無効（config/execution.toml [live].enabled = false）。ユーザーの明示指示が必要")
        if account_is_demo:
            raise ExecutionBlocked("mode=live だが接続先が demo 口座")
    return mode


def check_backtest_gate(strategy: str, params_hash: str, backtests_dir: Path) -> None:
    """同じ params_hash の最新レポートが CRITERIA_MET（holdout 実施済み）でなければ注文を出さない。"""
    reports = sorted((backtests_dir / strategy).glob("*.json")) if (backtests_dir / strategy).exists() else []
    matching = []
    for path in reports:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("params_hash") == params_hash:
            matching.append((data.get("generated_at_utc", ""), path.name, data))
    if not matching:
        raise ExecutionBlocked(f"{strategy} の現在のパラメータ({params_hash})のバックテスト報告がない")
    _, name, latest = max(matching, key=lambda m: m[0])
    status = latest.get("verdict", {}).get("status")
    if status != STATUS_PASS:
        raise ExecutionBlocked(f"最新のバックテスト {name} の判定が {status}（{STATUS_PASS} が必要）")


def is_halted(halt_file: Path) -> bool:
    return halt_file.exists()
