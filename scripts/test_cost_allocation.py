"""Module 11. Keep the classroom samples intact while testing live Floci tag edits."""
import io
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import pandas as pd
from botocore.exceptions import EndpointConnectionError
import streamlit as st

from smoke_test import APP, AppTest, by_label, file_hashes, metric, page, require_clean_app

sys.path.insert(0, str(APP.parent))
import cost_allocation as ca
import resource_tags as rt
from billing import demo_billing


def sample_inventory():
    return {key: {"ref": key, "tags": rt.sample_info(key)[3]} for key in rt.SAMPLES}


class AllocationTests(unittest.TestCase):
    def setUp(self):
        before = file_hashes()
        self.addCleanup(lambda: self.assertEqual(file_hashes(), before))

    def open_page(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Cost allocation")
        return at

    def test_live_floci_tagging(self):
        # Exercise all three service APIs in an isolated namespace.
        clients = rt.local_clients()
        keys = ["us-east-1-AmazonEC2", "us-west-2-AmazonS3", "us-west-2-AWSLambda", "us-east-1-sandbox"]
        samples = {key: rt.SAMPLES[key] for key in keys}
        prefix = "info49971-test-" + uuid4().hex[:12] + "-"
        with patch.object(rt, "PREFIX", prefix), patch.dict(rt.SAMPLES, samples, clear=True):
            self.assertFalse(rt.inventory(clients))
            try:
                rt.create_missing(clients, {})
                found = rt.inventory(clients)
                self.assertEqual(set(found), set(keys))
                self.assertEqual(found[keys[-1]]["tags"], {})
                self.assertNotIn("CostCenter", found[keys[-2]]["tags"])
                for key in keys:
                    values = dict(zip(rt.KEYS, ["Analytics", "Test", "Development", "DataTeam", "CC9999"]))
                    rt.update_tags(clients, key, found, values)
                updated = rt.inventory(clients)
                rt.create_missing(clients, updated)
                self.assertEqual(rt.inventory(clients), updated)
                for key in keys:
                    for field in rt.KEYS:
                        self.assertEqual(updated[key]["tags"][field], values[field])
            finally:
                for key, obj in rt.inventory(clients).items():
                    region, kind, name, _ = rt.sample_info(key)
                    self.assertTrue(name.startswith(prefix))
                    api = clients[region, kind]
                    if kind == "s3":
                        api.delete_bucket(Bucket=name)
                    elif kind == "lambda":
                        api.delete_function(FunctionName=name)
                    else:
                        api.terminate_instances(InstanceIds=[obj["ref"]])

    def test_monthly_totals_and_tag_groups(self):
        data = demo_billing()
        for month, total in [("Sep 2026", 4000), ("Oct 2026", 4500), ("Nov 2026", 5200)]:
            report = ca.resource_report(data, month, sample_inventory())
            self.assertEqual(report.Status.value_counts().to_dict(),
                             {"Complete": 5, "Incomplete": 1, "Untagged": 1})
            for dim in [*rt.KEYS, "Service", "Region"]:
                table = ca.allocate(report, dim)
                self.assertAlmostEqual(table["Cost (USD)"].sum(), total)
                self.assertAlmostEqual(table["Share (%)"].sum(), 100)
        costs = ca.allocate(report, "Department").set_index("Department")["Cost (USD)"].to_dict()
        self.assertEqual(costs, {"E-commerce": 3120, "Analytics": 1638.4, "IT Operations": 441.6})
        self.assertEqual(ca.allocate(report, "Environment")["Cost (USD)"].tolist(), [3561.60, 1638.40])
        self.assertEqual(ca.allocate(report, "Project")["Cost (USD)"].tolist(), [2966.4, 1638.4, 441.6, 153.6])

    def test_missing_tags_and_missing_resources(self):
        found = sample_inventory()
        found["us-east-1-AmazonEC2"]["tags"]["Department"] = "  "
        del found["us-east-1-AmazonS3"]
        report = ca.resource_report(demo_billing(), "Nov 2026", found)
        self.assertEqual((report.Status == "Missing resource").sum(), 1)
        costs = ca.allocate(report, "Department").set_index("Department")["Cost (USD)"]
        self.assertEqual(costs["Unallocated"], 2966.40)
        self.assertAlmostEqual(costs.sum(), 5200)
        with self.assertRaises(ValueError):
            rt.update_tags({("us-east-1", "ec2"): None}, "us-east-1-AmazonEC2", found,
                           found["us-east-1-AmazonEC2"]["tags"])

    def test_edit_and_export(self):
        found = sample_inventory()
        def save(clients, resource, existing, values):
            found[resource]["tags"].update(values)
            return values
        with patch.object(ca, "local_clients", return_value={}), patch.object(ca, "inventory", return_value=found), \
             patch.object(ca, "update_tags", side_effect=save):
            at = self.open_page()
            self.assertEqual(metric(at, "Untagged"), "1")
            self.assertEqual(metric(at, "Incomplete"), "1")
            by_label(at.selectbox, "Allocate by").select("CostCenter")
            by_label(at.selectbox, "Sample resource").select(rt.PREFIX + "ingest").run()
            self.assertEqual(at.dataframe[0].value.iloc[-1]["Cost (USD)"], 102.40)
            self.assertEqual(by_label(at.text_input, "CostCenter").value, "")
            by_label(at.text_input, "CostCenter").set_value("CC1002")
            with patch.object(st, "download_button", wraps=st.download_button) as export:
                by_label(at.button, "Save tags").click().run()
                require_clean_app(at)
                self.assertEqual(metric(at, "Incomplete"), "0")
                self.assertEqual(metric(at, "Monthly cost"), "$5,200.00")
                self.assertEqual(at.dataframe[0].value["Cost (USD)"].tolist(), [3120, 1638.4, 441.6])
                csv = pd.read_csv(io.StringIO(export.call_args.args[1]))
                self.assertTrue(set(rt.KEYS).issubset(csv.columns))
                self.assertEqual(len(csv), 7)
                self.assertAlmostEqual(csv["Cost (USD)"].sum(), 5200)
                self.assertTrue(csv.Source.str.contains("Simulated").all())

    def test_unavailable_floci(self):
        with patch.object(ca, "local_clients", side_effect=EndpointConnectionError(endpoint_url="http://floci:4566")):
            at = self.open_page()
            self.assertTrue(at.warning)
            self.assertFalse(at.metric)
            by_label(at.selectbox, "Data source").select("Modeled usage.csv").run()
            require_clean_app(at)
            self.assertAlmostEqual(at.dataframe[0].value.estimated_cost.sum(), 7.0348)


if __name__ == "__main__":
    unittest.main(verbosity=2)
