import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from tests.test_briefing_tools import brief, strategy
from tools.news import event_calendar as ec
from tools.news.config import load_events_config
from tools.news.event_calendar import Event, assert_plausible_counts, assess_event_risk, build_events, coverage_gaps

CFG = load_events_config()
CCFG = CFG["calendar"]
NOW = datetime(2024, 3, 6, 15, 0, tzinfo=timezone.utc)


def cfg_with(events: list[dict]) -> dict:
    return {**CFG, "calendar": {**CCFG, "events": events}}


class BuildEventsTest(unittest.TestCase):
    def test_fred_and_fixed_dates_are_merged_without_duplicates(self):
        cfg = cfg_with([{"name": "NFP", "release_name": "Employment Situation", "time_local": "08:30", "impact": "high",
                         "dates": ["2024-12-06", "2025-01-10"]}])
        with mock.patch.object(ec.fred, "resolve_release_ids", return_value={"Employment Situation": 50}), \
             mock.patch.object(ec.fred, "release_dates", return_value=[date(2024, 11, 1), date(2024, 12, 6)]):
            events = build_events(cfg, date(2024, 1, 1), date(2025, 12, 31))
        self.assertEqual([e.time_utc.date() for e in events], [date(2024, 11, 1), date(2024, 12, 6), date(2025, 1, 10)])

    def test_dates_only_spec_needs_no_fred_call_and_converts_et_to_utc(self):
        cfg = cfg_with([{"name": "FOMC", "time_local": "14:00", "impact": "high", "dates": ["2024-03-20", "2024-12-18", "2030-01-01"]}])
        with mock.patch.object(ec.fred, "resolve_release_ids", side_effect=AssertionError("FRED must not be called")):
            events = build_events(cfg, date(2024, 1, 1), date(2024, 12, 31))
        self.assertEqual([e.time_utc for e in events], [datetime(2024, 3, 20, 18, 0, tzinfo=timezone.utc), datetime(2024, 12, 18, 19, 0, tzinfo=timezone.utc)])

    def test_daily_dates_are_rejected(self):
        # FRED の "FOMC Press Release" は毎日の日付を返す。そのまま使うと全日 blackout になる
        days = [Event("FOMC", "high", datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)) for i in range(365)]
        with self.assertRaises(ValueError):
            assert_plausible_counts(days, CCFG["max_events_per_year"])
        assert_plausible_counts(days[:8], CCFG["max_events_per_year"])


class ShippedCalendarConfigTest(unittest.TestCase):
    def test_fomc_is_a_fixed_date_list_not_the_daily_fred_release(self):
        fomc = next(s for s in CCFG["events"] if s["name"] == "FOMC")
        self.assertNotIn("release_name", fomc)
        per_year = Counter(d[:4] for d in fomc["dates"])
        self.assertTrue(all(5 <= n <= 9 for n in per_year.values()), per_year)
        for d in fomc["dates"]:
            date.fromisoformat(d)

    def test_every_event_has_a_source_and_fixed_dates_are_sane(self):
        for spec in CCFG["events"]:
            self.assertTrue("release_name" in spec or "dates" in spec, spec["name"])
            for d in spec.get("dates", []):
                self.assertLess(Counter(x[:4] for x in spec["dates"])[d[:4]], CCFG["max_events_per_year"], spec["name"])

    def test_nfp_and_cpi_have_forward_dates_beyond_what_fred_knows(self):
        for name in ("NFP", "CPI"):
            spec = next(s for s in CCFG["events"] if s["name"] == name)
            self.assertIn("release_name", spec)
            self.assertTrue(any(d >= "2027-01-01" for d in spec["dates"]), name)


class CoverageTest(unittest.TestCase):
    def event(self, name, days_ahead, impact="high"):
        return Event(name, impact, NOW + timedelta(days=days_ahead))

    def test_gap_when_schedule_ends_before_the_horizon(self):
        events = [self.event("NFP", -30), self.event("CPI", 40)]
        self.assertEqual(coverage_gaps(events, NOW, CCFG), ["NFP"])

    def test_known_far_future_date_is_not_a_gap(self):
        self.assertEqual(coverage_gaps([self.event("FOMC", 300)], NOW, CCFG), [])

    def test_medium_impact_types_are_ignored(self):
        self.assertEqual(coverage_gaps([self.event("GDP", -30, impact="medium")], NOW, CCFG), [])

    def test_assessment_exposes_gaps_and_briefing_warns(self):
        events = [self.event("NFP", -30)]
        self.assertEqual(assess_event_risk(events, NOW, CFG)["coverage_gaps"], ["NFP"])
        b = brief(strategy(), events=events)
        self.assertTrue(any("ปฏิทินข่าวล่วงหน้าไม่ครอบคลุม" in w for w in b["plan"]["warnings"]))


if __name__ == "__main__":
    unittest.main()
