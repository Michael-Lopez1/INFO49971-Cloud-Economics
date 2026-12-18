"""Module 7 tests. All changes are simulations held in memory."""
import io
import itertools
import json
import sys
import unittest
from unittest.mock import patch

import pandas as pd
import streamlit as st

from smoke_test import APP, AppTest, file_hashes, metric, page, require_clean_app

sys.path.insert(0, str(APP.parent))
from billing import demo_billing
from optimizer import UTILIZATION, evaluate, monthly_plan, recommend


class OptimizerTests(unittest.TestCase):
    def setUp(self):
        self.data = demo_billing()
        self.plan = monthly_plan(self.data, UTILIZATION)

    def test_month_and_priority(self):
        self.assertEqual(sum(r["original_cents"] for r in self.plan), 520000)
        findings = [r for r in self.plan if r["savings_cents"]]
        self.assertEqual(len({r["action"] for r in findings}), 5)
        self.assertEqual([r["savings_cents"] for r in findings], [38400, 34560, 8280, 7360, 2400])
        self.assertTrue(all(r["finding"] and r["check"] for r in findings))
        self.assertEqual([r["avoided"] for r in findings], [4000, 3600, 3600, 3200, 120000000])

    def test_all_combinations(self):
        savings = {"us-west-2-AmazonEC2": 384, "us-east-1-AmazonEC2": 345.60,
                   "us-east-1-AmazonS3": 82.80, "us-west-2-AmazonS3": 73.60,
                   "us-east-1-AWSLambda": 24}
        for n in range(6):
            for chosen in itertools.combinations(savings, n):
                with self.subTest(selected=chosen):
                    report = evaluate(self.plan, set(chosen))
                    expected = sum(savings[s] for s in chosen)
                    self.assertEqual(report.selected.sum(), n)
                    self.assertEqual(report.resource.nunique(), 6)
                    self.assertAlmostEqual(report.savings_usd.sum(), expected)
                    self.assertAlmostEqual(report.after_usd.sum(), 5200 - expected)
                    self.assertTrue(report.after_quantity.ge(0).all())
                    unchanged = report[~report.selected]
                    self.assertTrue(unchanged.before_quantity.eq(unchanged.after_quantity).all())

    def test_rules_require_evidence_and_headroom(self):
        self.assertFalse(any(r["savings_cents"] for r in monthly_plan(self.data, {})))
        for cpu, ram in [(25, 90), (90, 25), (70, 70)]:
            self.assertIsNone(recommend("AmazonEC2", "Hrs", 24000,
                                        dict(instances=60, peak_cpu=cpu, peak_memory=ram)))
        self.assertIsNone(recommend("AmazonEC2", "Hrs", 800, dict(instances=2, peak_cpu=5, peak_memory=10)))
        self.assertIsNone(recommend("AmazonEC2", "Hrs", 800, dict(instances=2, peak_cpu=5)))
        with self.assertRaises(ValueError):
            monthly_plan(self.data, {"us-east-1-AmazonS3": {"duplicate_gb_months": 30000}})

    def test_uses_billing_rates_and_ignores_other_months(self):
        mask = self.data.resource_id.eq("us-west-2-AmazonEC2") & self.data.date.dt.month.eq(11)
        self.data.loc[mask, "unit_price"] *= 2
        self.data.loc[mask, "estimated_cost"] *= 2
        self.data.loc[self.data.date.dt.month.eq(10), "estimated_cost"] *= 100
        plan = monthly_plan(self.data, UTILIZATION)
        self.assertEqual(plan[0]["savings_cents"], 76800)
        self.assertEqual(sum(r["original_cents"] for r in plan), 673600)

    def test_projected_cpu_and_memory_follow_rightsizing(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Optimization recommendations")
        chart = json.loads(at.get("plotly_chart")[1].proto.spec)
        self.assertEqual(chart["data"][0]["x"], ["CPU", "Memory"])
        self.assertEqual(chart["data"][0]["y"], [59, 52])
        self.assertEqual(chart["data"][1]["y"], [69.4, 61.2])
        self.assertEqual(chart["layout"]["shapes"][0]["y0"], 70)
        next(box for box in at.checkbox if "Right-size" in box.label).uncheck().run()
        require_clean_app(at)
        chart = json.loads(at.get("plotly_chart")[1].proto.spec)
        self.assertEqual(chart["data"][1]["y"], [59, 52])

    def test_storage_and_backup_changes_are_independent(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Optimization recommendations")
        table = at.dataframe[0].value.set_index("Category")
        self.assertEqual(table.loc["Application files"].tolist(), [28800, 25200, "$662.40", "$579.60", "$82.80"])
        self.assertEqual(table.loc["Backups"].tolist(), [19200, 16000, "$441.60", "$368.00", "$73.60"])
        next(box for box in at.checkbox if "backups" in box.label).uncheck().run()
        require_clean_app(at)
        table = at.dataframe[0].value.set_index("Category")
        self.assertEqual(table.loc["Backups"].tolist(), [19200, 19200, "$441.60", "$441.60", "$0.00"])
        self.assertEqual(table.loc["Application files", "Savings"], "$82.80")
        self.assertEqual(metric(at, "Monthly savings"), "$836.40")

    def test_dashboard_selection_and_export(self):
        self.enterContext(patch("optimizer.load_settings", return_value=({"Total": 5000}, 80)))
        before = file_hashes()
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Optimization recommendations")
        self.assertEqual(metric(at, "Projected cost"), "$4,290.00")
        self.assertIn("17.5% savings", at.success[0].value)
        self.assertIn("15% target met", at.success[0].value)
        self.assertEqual(len(at.get("plotly_chart")), 2)
        with patch.object(st, "download_button", wraps=st.download_button) as download:
            at.checkbox[0].uncheck().run()
            require_clean_app(at)
            self.assertEqual(metric(at, "Monthly savings"), "$526.00")
            self.assertIn("target missed", at.warning[0].value)
            self.assertIn("$326.00 under", at.warning[0].value)
            csv = pd.read_csv(io.StringIO(download.call_args.args[1]))
            self.assertEqual(csv.selected.sum(), 4)
            self.assertAlmostEqual(csv.after_usd.sum(), 4674)
            self.assertTrue(csv.source.str.contains("Simulated").all())
        for change in at.checkbox:
            change.uncheck()
        at.run()
        require_clean_app(at)
        self.assertEqual(metric(at, "Monthly savings"), "$0.00")
        self.assertEqual(metric(at, "Projected cost"), "$5,200.00")
        self.assertIn("$200.00 over", at.warning[0].value)
        self.assertEqual(before, file_hashes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
