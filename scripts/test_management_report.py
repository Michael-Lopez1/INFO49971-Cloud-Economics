"""Module 8. Check the Streamlit report and actual CSV payload together."""
import io
import sys
import unittest
from unittest.mock import patch

import pandas as pd
import streamlit as st

from smoke_test import APP, AppTest, file_hashes, metric, page, require_clean_app

sys.path.insert(0, str(APP.parent))
from budget_manager import DEFAULTS


class ManagementReportTests(unittest.TestCase):
    def setUp(self):
        before = file_hashes()
        self.addCleanup(lambda: self.assertEqual(before, file_hashes()))
        self.settings = self.enterContext(patch("management_report.load_settings",
                                                return_value=(DEFAULTS.copy(), 80)))
        self.download = self.enterContext(patch.object(st, "download_button", wraps=st.download_button))
        self.at = AppTest.from_file(str(APP), default_timeout=30).run()
        require_clean_app(self.at)

    def report(self):
        label, csv, name, mime = self.download.call_args.args
        self.assertEqual((label, name, mime), ("Download report CSV", "management_report_2026-11.csv", "text/csv"))
        return pd.read_csv(io.StringIO(csv), keep_default_na=False)

    def test_management_dashboard_and_export(self):
        at = self.at
        self.assertEqual(len(at.get("plotly_chart")), 4)
        self.assertEqual(metric(at, "Monthly spending"), "$5,200.00")
        self.assertEqual(metric(at, "Annual estimate"), "$62,400.00")
        self.assertEqual(metric(at, "Budget utilization"), "104.0%")
        self.assertEqual(metric(at, "Savings rate"), "17.5%")
        self.assertEqual(metric(at, "15% target"), "Met")
        self.assertEqual(metric(at, "Projected spending"), "$4,290.00")
        report = self.report()
        self.assertTrue(report.Source.str.contains("Simulated").all())
        summary = report[report.Section == "Summary"].set_index("Item").Value
        self.assertEqual(summary["15% target"], "Met")
        self.assertEqual(float(summary["Annual estimate"]), 62400)
        self.assertEqual(float(summary["Monthly savings"]), 910)
        self.assertEqual(float(summary["Projected spending"]), 4290)
        values = report[report.Section != "Summary"].copy()
        values["Value"] = values.Value.astype(float)
        self.assertEqual(values[values.Section == "Monthly spending"].set_index("Month").Value.to_dict(),
                         {"2026-09": 4000, "2026-10": 4500, "2026-11": 5200})
        for section, count in [("Service", 3), ("Region", 2), ("Department", 3)]:
            group = values[values.Section == section]
            self.assertEqual(len(group), count)
            self.assertAlmostEqual(group.Value.sum(), 5200)
        selected = values[values.Section == "Selected savings"]
        self.assertEqual(len(selected), 5)
        self.assertAlmostEqual(selected.Value.sum(), 910)
        self.assertEqual(set(selected.Item), set(at.dataframe[0].value.action))

    def test_optimizer_selection_survives_navigation(self):
        at = self.at
        page(at, "Optimization recommendations")
        at.checkbox[0].uncheck().run()
        page(at, "Executive overview")
        self.assertEqual(metric(at, "Monthly savings"), "$526.00")
        self.assertEqual(metric(at, "15% target"), "Missed")
        csv = self.report()
        self.assertAlmostEqual(csv[csv.Section == "Selected savings"].Value.astype(float).sum(), 526)
        page(at, "Optimization recommendations")
        self.assertFalse(at.checkbox[0].value)
        for box in at.checkbox:
            box.uncheck()
        at.run()
        page(at, "Executive overview")
        self.assertEqual(metric(at, "Monthly savings"), "$0.00")
        self.assertEqual(metric(at, "Projected spending"), "$5,200.00")
        self.assertFalse((self.report().Section == "Selected savings").any())

    def test_saved_budget_updates_screen_and_download(self):
        self.settings.return_value = ({**DEFAULTS, "Total": 6500}, 80)
        self.at.run()
        require_clean_app(self.at)
        self.assertEqual(metric(self.at, "Monthly budget"), "$6,500.00")
        self.assertEqual(metric(self.at, "Budget utilization"), "80.0%")
        csv = self.report()
        summary = csv[csv.Section == "Summary"].set_index("Item").Value
        self.assertEqual(float(summary["Budget utilization"]), 80)
        self.assertEqual(float(summary["Monthly budget"]), 6500)

    def test_invalid_budget_blocks_report(self):
        self.settings.side_effect = ValueError("Invalid settings")
        self.at.run()
        require_clean_app(self.at)
        self.assertIn("demo_budgets.json", self.at.error[0].value)
        self.assertFalse(self.at.get("download_button"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
