import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd

from tools.analysis.config import load_analysis_config
from tools.briefing.build import (
    ACTION_BLOCKED, ACTION_CANDIDATE, ACTION_NO_SIGNAL, build_briefing, render_markdown,
)
from tools.data.config import load_market_config
from tools.news.config import load_events_config
from tools.news.event_calendar import Event
from tools.risk.config import load_risk_config
from tools.risk.manager import AccountState
from tools.strategy.loader import load_params

SYMBOL = load_market_config()["market"]["symbols"][0]
PARAMS = load_params("donchian_trend")
RISK = load_risk_config()
RISK["limits"]["risk_per_trade_pct"] = 0.5  # テストは設定ファイルの値に依存させない
NOW = datetime(2024, 3, 6, 15, 0, tzinfo=timezone.utc)
INFO = {
    "point": 0.01, "trade_tick_size": 0.01, "trade_tick_value": 1.0, "trade_contract_size": 100,
    "volume_min": 0.01, "volume_max": 100.0, "volume_step": 0.01,
}


def bars(last_open, periods, freq, seed):
    rng = np.random.default_rng(seed)
    close = 2000 + np.cumsum(rng.normal(0.1, 2.0, periods))
    return pd.DataFrame({
        "time": pd.date_range(end=last_open, periods=periods, freq=freq, tz="UTC"),
        "open": close, "high": close + 2, "low": close - 2, "close": close, "spread": 10,
    })


def strategy(**flags):
    def generate_signals(d1, h4, params):
        n = len(h4)
        col = lambda name: np.array([False] * (n - 1) + [bool(flags.get(name, False))])
        enter = col("enter_long") | col("enter_short")
        return pd.DataFrame({
            "time": h4["time"], "enter_long": col("enter_long"), "enter_short": col("enter_short"),
            "exit_long": col("exit_long"), "exit_short": col("exit_short"),
            "stop_distance": np.where(enter, 20.0, np.nan),
            "entry_reason": np.where(enter, "テスト: 高値ブレイク", ""),
        })
    return SimpleNamespace(generate_signals=generate_signals)


def brief(module, **over):
    last_open = NOW - timedelta(hours=4, minutes=10)
    args = dict(
        symbol=SYMBOL, strategy="stub", params=PARAMS, module=module,
        d1=bars(last_open.replace(hour=0, minute=0), 900, "D", 1), h4=bars(last_open, 1800, "4h", 2),
        symbol_info=INFO, events=[Event("CPI", "high", datetime(2024, 4, 10, 12, 30, tzinfo=timezone.utc))],
        macro={"macro_bias": "neutral", "score": 0.0}, macro_error=None, strategy_status="CRITERIA_MET",
        risk_state=AccountState(10_000.0, 10_000.0, 10_000.0, 10_000.0), risk_cfg=RISK,
        analysis_cfg=load_analysis_config(), events_cfg=load_events_config(), stale_data_hours=30, now=NOW,
    )
    args.update(over)
    return build_briefing(**args)


class PlanTest(unittest.TestCase):
    def test_no_signal(self):
        b = brief(strategy())
        self.assertEqual(b["plan"]["action"], ACTION_NO_SIGNAL)

    def test_all_clear_gives_candidate_with_sized_lots(self):
        b = brief(strategy(enter_long=True))
        self.assertEqual(b["plan"]["action"], ACTION_CANDIDATE)
        self.assertEqual(b["plan"]["lots"], 0.02)
        self.assertIn("高値ブレイク", b["plan"]["entry_reason"])

    def test_unproven_strategy_blocks(self):
        for status in ("UNTESTED", "FAIL", "IN_SAMPLE_PASSED_HOLDOUT_NOT_RUN"):
            b = brief(strategy(enter_long=True), strategy_status=status)
            self.assertEqual(b["plan"]["action"], ACTION_BLOCKED)
            self.assertTrue(any("backtest" in x for x in b["plan"]["blockers"]))

    def test_missing_event_calendar_blocks(self):
        b = brief(strategy(enter_long=True), events=None)
        self.assertEqual(b["plan"]["action"], ACTION_BLOCKED)

    def test_event_blackout_blocks_via_risk(self):
        near = [Event("CPI", "high", NOW + timedelta(hours=1))]
        b = brief(strategy(enter_long=True), events=near)
        self.assertEqual(b["plan"]["action"], ACTION_BLOCKED)
        self.assertTrue(any("blackout" in x for x in b["plan"]["blockers"]))

    def test_risk_halt_blocks(self):
        halted = AccountState(10_000.0, 10_000.0, 10_000.0, 10_000.0, halted=True)
        self.assertEqual(brief(strategy(enter_long=True), risk_state=halted)["plan"]["action"], ACTION_BLOCKED)

    def test_stale_data_blocks_entries(self):
        b = brief(strategy(enter_long=True), now=NOW + timedelta(hours=60))
        self.assertTrue(b["data"]["stale"])
        self.assertEqual(b["plan"]["action"], ACTION_BLOCKED)

    def test_all_blockers_are_listed_together(self):
        b = brief(strategy(enter_long=True), events=None, strategy_status="FAIL")
        self.assertGreaterEqual(len(b["plan"]["blockers"]), 2)

    def test_macro_missing_is_warning_not_blocker(self):
        b = brief(strategy(enter_long=True), macro=None, macro_error="FRED_API_KEY 未設定")
        self.assertEqual(b["plan"]["action"], ACTION_CANDIDATE)
        self.assertTrue(any("macro" in w for w in b["plan"]["warnings"]))

    def test_signal_against_macro_bias_warns_but_does_not_block(self):
        b = brief(strategy(enter_short=True), macro={"macro_bias": "bullish", "score": 0.5})
        self.assertEqual(b["plan"]["action"], ACTION_CANDIDATE)
        self.assertTrue(any("สวนทาง" in w for w in b["plan"]["warnings"]))

    def test_contract_violation_raises(self):
        bad = SimpleNamespace(generate_signals=lambda d1, h4, p: strategy(enter_long=True).generate_signals(d1, h4, p).assign(entry_reason=""))
        with self.assertRaises(ValueError):
            brief(bad)


class RenderTest(unittest.TestCase):
    def test_markdown_contains_decision_reason_and_disclaimer(self):
        text = render_markdown(brief(strategy(enter_long=True)))
        for expected in ("รออนุมัติจากคุณ", "เหตุผลที่เข้า", "高値ブレイク", "ไม่ส่ง order", "macro bias"):
            self.assertIn(expected, text)

    def test_blocked_markdown_lists_blockers(self):
        text = render_markdown(brief(strategy(enter_long=True), strategy_status="FAIL"))
        self.assertIn("ไม่เทรด", text)
        self.assertIn("🚫", text)

    def test_no_signal_markdown(self):
        self.assertIn("ไม่มีสัญญาณเข้า", render_markdown(brief(strategy())))


if __name__ == "__main__":
    unittest.main()
