"""Module 9 checks. Editable settings and write calls are isolated from the user's budgets."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from botocore.exceptions import EndpointConnectionError

from smoke_test import APP, AppTest, by_label, file_hashes, metric, page, require_clean_app

sys.path.insert(0, str(APP.parent))
import budget_manager as bm
from billing import demo_billing


class BudgetTests(unittest.TestCase):
    def setUp(self):
        before = file_hashes()
        self.addCleanup(lambda: self.assertEqual(before, file_hashes()))
        temp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(bm, "SETTINGS", Path(temp) / "demo_budgets.json"))

    def dashboard(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Budgets & alerts")
        return at

    def test_status_boundaries(self):
        for amount, expected in [(0, "Normal"), (79.99, "Normal"), (80, "Warning"),
                                 (99.99, "Warning"), (100, "Reached"), (100.01, "Exceeded")]:
            self.assertEqual(bm.performance(amount, 100, 80)["Status"], expected)
        self.assertEqual(bm.performance(85, 100, 90)["Status"], "Normal")

    def test_three_months_and_department_totals(self):
        demo = demo_billing()
        for month, amount in [("Sep 2026", 4000), ("Oct 2026", 4500), ("Nov 2026", 5200)]:
            overall, departments = bm.monthly_results(demo, month, bm.DEFAULTS, 80)
            self.assertEqual(overall["Spent"], amount)
            self.assertEqual(len(departments), 3)
            self.assertEqual(sum(d["Budget"] for d in departments), 5000)
            self.assertAlmostEqual(sum(d["Spent"] for d in departments), amount)
            self.assertAlmostEqual(sum(d["Remaining"] for d in departments), 5000 - amount)
        self.assertEqual(overall["Used"], 104)
        self.assertEqual(overall["Remaining"], -200)
        self.assertEqual([d["Status"] for d in departments], ["Exceeded", "Warning", "Normal"])
        self.assertEqual([d["Spent"] for d in departments], [3120, 1638.40, 441.60])

    def test_saved_limits_and_threshold(self):
        with patch.object(bm, "local_budgets", return_value=(None, "test")), \
             patch.object(bm, "sync_limits", return_value=True) as sync:
            at = self.dashboard()
            self.assertFalse(any(e.label == "Edit monthly budgets" for e in at.expander))
            self.assertFalse(any("Floci budgets synced" in c.value for c in at.caption))
            self.assertEqual(len(at.number_input), 5)
            self.assertEqual(metric(at, "Budget utilization"), "104.0%")
            self.assertIn("$200.00", at.error[0].value)
            by_label(at.selectbox, "Billing month").select("Sep 2026").run()
            require_clean_app(at)
            self.assertEqual(metric(at, "Budget utilization"), "80.0%")
            self.assertIn("$1,000.00 remaining", at.warning[0].value)
            by_label(at.number_input, "Overall budget (USD)").set_value(5200)
            by_label(at.number_input, "Warn at (%)").set_value(95)
            by_label(at.number_input, "E-commerce (USD)").set_value(2900)
            by_label(at.button, "Save budgets").click().run()
            require_clean_app(at)
            self.assertTrue(sync.call_args.kwargs["save"])
            self.assertEqual(bm.load_settings()[1], 95)
            self.assertEqual(bm.load_settings()[0]["E-commerce"], 2900)
            fresh = self.dashboard()
            self.assertEqual(metric(fresh, "Monthly budget"), "$5,200")
            self.assertEqual(metric(fresh, "Budget utilization"), "100.0%")
            self.assertTrue(any("reached" in m.value for m in fresh.warning))
            page(fresh, "Optimization recommendations")
            self.assertIn("$910.00 under the $5,200 budget", fresh.success[0].value)

    def test_offline_fallback(self):
        with patch.object(bm, "local_budgets", side_effect=EndpointConnectionError(endpoint_url="http://floci:4566")):
            at = self.dashboard()
            self.assertEqual(metric(at, "Budget utilization"), "104.0%")
            self.assertTrue(any("Using local limits" in m.value for m in at.warning))
            by_label(at.number_input, "Warn at (%)").set_value(70)
            by_label(at.button, "Save budgets").click().run()
            require_clean_app(at)
            self.assertEqual(bm.load_settings()[1], 70)
            self.assertTrue(any("IT Operations" in m.value and "Warning" in m.value for m in at.markdown))

    def test_local_floci_create_update_read(self):
        from uuid import uuid4
        client, account = bm.local_budgets()
        prefix = "INFO49971-test-" + uuid4().hex + "-"
        try:
            self.assertFalse(bm.sync_limits(client, account, bm.DEFAULTS, prefix=prefix))
            self.assertTrue(bm.sync_limits(client, account, bm.DEFAULTS, save=True, prefix=prefix))
            changed = dict(bm.DEFAULTS, Analytics=1900)
            self.assertFalse(bm.sync_limits(client, account, changed, prefix=prefix))
            self.assertTrue(bm.sync_limits(client, account, changed, save=True, prefix=prefix))
            self.assertTrue(bm.sync_limits(client, account, changed, prefix=prefix))
        finally:
            for name in bm.DEFAULTS:
                try:
                    client.delete_budget(AccountId=account, BudgetName=prefix + name)
                except bm.ClientError as error:
                    if error.response["Error"]["Code"] != "NotFoundException":
                        raise


if __name__ == "__main__":
    unittest.main(verbosity=2)
