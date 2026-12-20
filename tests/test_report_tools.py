import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from tools.report.daily import load_trades, render_day, render_report

ROWS = [
    # 3/4 に入って 3/5 に stop、3/5 にもう 1 本入って 3/6 に利確
    {"entry_time": "2024-03-04T09:00:00+00:00", "exit_time": "2024-03-05T13:00:00+00:00", "side": 1,
     "entry_price": 2030.5, "exit_price": 2018.2, "stop_distance": 12.3, "net_r": -1.05, "cost_r": 0.05,
     "exit_reason": "stop", "entry_reason": "D1 上昇トレンド、H4 終値 2030.40 が直近20本高値 2029.90 を上抜け"},
    {"entry_time": "2024-03-05T17:00:00+00:00", "exit_time": "2024-03-06T05:00:00+00:00", "side": -1,
     "entry_price": 2010.0, "exit_price": 1990.0, "stop_distance": 10.0, "net_r": 1.9, "cost_r": 0.1,
     "exit_reason": "signal", "entry_reason": "D1 下降トレンド、H4 終値 2010.10 が直近20本安値 2010.50 を下抜け"},
]


def trades(tz="UTC", extra=None):
    df = pd.DataFrame(ROWS)
    if extra:
        for k, v in extra.items():
            df[k] = v
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "t.csv"
        df.to_csv(path, index=False)
        return load_trades(path, tz)


class DailyReportTest(unittest.TestCase):
    def test_counts_open_and_closed_on_their_own_days(self):
        t = trades()
        d5 = render_day(t, date(2024, 3, 5), risk_pct=1.0)
        self.assertIn("เปิดไม้ใหม่: **1**", d5)
        self.assertIn("ปิดไม้: **1**", d5)
        self.assertIn("-1.05R", d5)

    def test_entry_reason_shown_with_numbers(self):
        d4 = render_day(trades(), date(2024, 3, 4), risk_pct=1.0)
        self.assertIn("เหตุผลที่เข้า", d4)
        self.assertIn("2029.90", d4)

    def test_realized_r_counts_only_trades_closed_that_day(self):
        d6 = render_day(trades(), date(2024, 3, 6), risk_pct=1.0)
        self.assertIn("+1.90R", d6)
        self.assertNotIn("-1.05R", d6)

    def test_percent_of_equity_uses_risk_pct(self):
        d6 = render_day(trades(), date(2024, 3, 6), risk_pct=0.5)
        self.assertIn("+0.95%", d6)

    def test_display_timezone_moves_the_day(self):
        # UTC 17:00 は UTC+8 では翌日 01:00
        t = trades(tz="Asia/Bangkok")
        self.assertEqual(t["entry_day"].iloc[1], date(2024, 3, 6))

    def test_context_and_money_columns_are_optional_extras(self):
        t = trades(extra={"context": "event_risk=clear, macro=bullish", "pnl": 12.5})
        out = render_day(t, date(2024, 3, 4), risk_pct=1.0)
        self.assertIn("event_risk=clear", out)
        out6 = render_day(t, date(2024, 3, 6), risk_pct=1.0)
        self.assertIn("เงินจริง", out6)

    def test_report_range_summary_and_empty_range(self):
        t = trades()
        rep = render_report(t, date(2024, 3, 4), date(2024, 3, 6), "T", "UTC", 1.0)
        self.assertIn("3 วันที่มีการเทรด", rep)
        self.assertIn("+0.85R", rep)  # -1.05 + 1.9
        empty = render_report(t, date(2024, 4, 1), date(2024, 4, 2), "T", "UTC", 1.0)
        self.assertIn("ไม่มีไม้ในช่วง", empty)

    def test_missing_columns_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "bad.csv"
            pd.DataFrame({"entry_time": ["2024-01-01"]}).to_csv(path, index=False)
            with self.assertRaises(ValueError):
                load_trades(path, "UTC")


if __name__ == "__main__":
    unittest.main()
