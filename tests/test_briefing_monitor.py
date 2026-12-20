import unittest
from datetime import timedelta

from tests.test_briefing_tools import NOW, brief, strategy
from tools.briefing.build import ACTION_MONITOR, STATUS_NONE, render_markdown
from tools.news.event_calendar import Event


def monitor(**over):
    return brief(None, strategy=None, strategy_status=STATUS_NONE, **over)


class MonitorModeTest(unittest.TestCase):
    def test_no_strategy_means_monitor_only_with_no_signal_or_sizing(self):
        b = monitor()
        self.assertEqual(b["plan"]["action"], ACTION_MONITOR)
        self.assertEqual(b["signal"]["side"], 0)
        self.assertNotIn("lots", b["plan"])
        self.assertEqual(b["plan"]["blockers"], [])
        self.assertIsNone(b["strategy"])

    def test_context_is_still_reported(self):
        b = monitor(macro=None, macro_error="FRED_API_KEY missing", now=NOW + timedelta(hours=60))
        self.assertTrue(b["data"]["stale"])
        warnings = " ".join(b["plan"]["warnings"])
        self.assertIn("macro", warnings)
        self.assertIn("ข้อมูลเก่า", warnings)
        self.assertIn("volatility", b["technical"])

    def test_render_says_monitor_and_lists_upcoming_events(self):
        events = [Event("NFP", "high", NOW + timedelta(days=3)), Event("CPI", "high", NOW + timedelta(days=8)),
                  Event("GDP", "medium", NOW + timedelta(days=9))]
        text = render_markdown(monitor(events=events))
        self.assertIn("โหมดเฝ้าตลาด", text)
        self.assertIn("ไม่มีกลยุทธ์ที่ใช้งาน", text)
        self.assertEqual(text.count("ข่าวถัดไป"), 3)
        self.assertNotIn("เหตุผลที่เข้า", text)

    def test_with_a_strategy_the_normal_plan_is_unchanged(self):
        self.assertNotEqual(brief(strategy())["plan"]["action"], ACTION_MONITOR)


if __name__ == "__main__":
    unittest.main()
