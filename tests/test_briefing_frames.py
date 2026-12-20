import unittest
from datetime import timedelta

from tests.test_briefing_tools import NOW, bars, brief, strategy


class TechnicalFramesTest(unittest.TestCase):
    def test_technical_section_uses_the_frames_given_for_it_not_the_strategy_frames(self):
        last_open = NOW - timedelta(hours=4, minutes=10)
        tech_d1 = bars(last_open.replace(hour=0, minute=0) - timedelta(days=3), 900, "D", 11)
        tech_h4 = bars(last_open - timedelta(hours=8), 1800, "4h", 12)

        default = brief(strategy())
        explicit = brief(strategy(), technical_frames=(tech_d1, tech_h4))

        self.assertEqual(explicit["technical"]["direction"]["last_bar_utc"], tech_d1["time"].iloc[-1].isoformat())
        self.assertEqual(explicit["technical"]["signal"]["last_bar_utc"], tech_h4["time"].iloc[-1].isoformat())
        self.assertNotEqual(default["technical"]["direction"]["last_bar_utc"], explicit["technical"]["direction"]["last_bar_utc"])
        # 鮮度の判定は strategy のシグナル足（brief の h4）のまま
        self.assertEqual(default["data"]["last_h4_bar_utc"], explicit["data"]["last_h4_bar_utc"])


if __name__ == "__main__":
    unittest.main()
