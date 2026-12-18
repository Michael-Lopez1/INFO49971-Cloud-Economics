"""Run with docker compose exec -T dashboard python scripts/test_ec2_builder.py."""
import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import ec2_builder
from estimator import catalog_for
from pricing_client import FlociPricingClient
from smoke_test import APP, by_label, file_hashes, page, require_clean_app


def product(price="0.0104", unit="Hrs", region="us-east-1"):
    dimension = {"pricePerUnit": {"USD": price}, "unit": unit,
                 "beginRange": "0", "endRange": "Inf"}
    return {
        "serviceCode": "AmazonEC2",
        "product": {"productFamily": "Compute Instance", "attributes": {
            "instanceType": "t3.micro", "regionCode": region, "operatingSystem": "Linux",
            "tenancy": "Shared", "preInstalledSw": "NA"}},
        "terms": {"OnDemand": {"term": {"priceDimensions": {"dim": dimension}}}},
    }


class BuilderTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "scenarios.json"
        self.enterContext(patch.object(ec2_builder, "SCENARIOS", self.path))

    def open_page(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Builder & Estimator")
        self.assertFalse(at.error)
        return at

    def test_price_matching(self):
        windows = product("0.50")
        windows["product"]["attributes"]["operatingSystem"] = "Windows"
        rates = catalog_for("EC2", [windows, product(region="us-west-2", price="0.02"),
                                         json.dumps(product()), product(unit="GB-Mo")])
        self.assertEqual(rates[("t3.micro", "us-east-1")], {(Decimal("0.0104"), Decimal("Infinity"))})
        self.assertEqual(rates[("t3.micro", "us-west-2")], {(Decimal("0.02"), Decimal("Infinity"))})
        for price in (None, "0", "-1", "NaN", "bad"):
            self.assertFalse(catalog_for("EC2", [product(price)])[("t3.micro", "us-east-1")])

    def test_missing_or_ambiguous_prices_hide_estimate(self):
        with patch.object(FlociPricingClient, "search_products", return_value=[product()]) as query:
            at = self.open_page()
            self.assertEqual([m.value for m in at.metric], ["$7.59", "$91.10"])
            for products in ([], [product(None)], [product(unit="GB")], [product(), product("1")]):
                query.return_value = products
                at.run()
                require_clean_app(at)
                self.assertTrue(at.warning)
                self.assertFalse(at.metric)

    def test_unsupported_combination(self):
        other = product(region="us-west-2")
        other["product"]["attributes"]["instanceType"] = "m5.large"
        with patch.object(FlociPricingClient, "search_products", return_value=[product(), other]):
            at = self.open_page()
            at.selectbox(key="ec2_region").select("us-west-2").run()
            require_clean_app(at)
            self.assertIn("does not offer", at.warning[0].value)
            self.assertFalse(at.metric)

    def test_live_floci_save_and_reload(self):
        before = file_hashes()
        at = self.open_page()
        at.selectbox(key="ec2_type").select("m5.large")
        at.number_input(key="ec2_count").set_value(3)
        at.number_input(key="ec2_hours").set_value(100).run()
        self.assertEqual([m.value for m in at.metric], ["$28.80", "$345.60"])
        self.assertIn("$0.096/instance-hour", at.text[1].value)
        self.assertIn("$0.2880/hour", at.text[2].value)
        by_label(at.button, "Save scenario").click().run()
        self.assertTrue(at.warning)
        self.assertFalse(self.path.exists())
        at.text_input(key="ec2_name").set_value("Test fleet")
        by_label(at.button, "Save scenario").click().run()
        require_clean_app(at)
        self.assertTrue(at.success)
        original = self.path.read_bytes()
        at.number_input(key="ec2_hours").set_value(0).run()
        self.assertEqual([m.value for m in at.metric], ["$0.00", "$0.00"])
        by_label(at.button, "Save scenario").click().run()
        self.assertTrue(at.warning)
        self.assertEqual(self.path.read_bytes(), original)
        fresh = self.open_page()
        by_label(fresh.button, "Load scenario").click().run()
        require_clean_app(fresh)
        self.assertEqual(fresh.selectbox(key="ec2_type").value, "m5.large")
        self.assertEqual(fresh.number_input(key="ec2_count").value, 3)
        self.assertEqual(fresh.number_input(key="ec2_hours").value, 100)
        self.assertEqual([m.value for m in fresh.metric], ["$28.80", "$345.60"])
        self.assertEqual(before, file_hashes())


    def test_live_mixed_scenario_and_legacy_reload(self):
        before = file_hashes()
        legacy = dict(ec2_type="c5.large", ec2_region="us-east-1", ec2_count=2, ec2_hours=10)
        self.path.write_text(json.dumps({"Legacy": legacy}))
        at = self.open_page()
        at.checkbox(key="include_S3").check()
        at.checkbox(key="include_Lambda").check().run()
        at.selectbox(key="ec2_type").select("m5.large")
        at.number_input(key="ec2_count").set_value(3)
        at.number_input(key="ec2_hours").set_value(100)
        at.number_input(key="s3_gb").set_value(500)
        at.number_input(key="lambda_requests").set_value(2000000).run()
        require_clean_app(at)
        self.assertEqual([m.value for m in at.metric], ["$40.70", "$488.40"])
        self.assertIn("$1.3381", at.text[0].value)
        self.assertIn("$0.055753", at.text[0].value)
        table = at.dataframe[0].value
        self.assertEqual(table["Service"].tolist(), ["EC2", "S3", "Lambda"])
        self.assertEqual(table["Monthly total"].tolist(), ["$28.80", "$11.50", "$0.40"])
        self.assertEqual(table["Each"].iloc[0], "$9.6000")
        self.assertEqual(len(at.get("plotly_chart")), 1)
        at.text_input(key="ec2_name").set_value("Mixed")
        by_label(at.button, "Save scenario").click().run()
        self.assertEqual(json.loads(self.path.read_text())["Legacy"], legacy)

        fresh = self.open_page()
        by_label(fresh.selectbox, "Saved scenarios").select("Mixed")
        by_label(fresh.button, "Load scenario").click().run()
        require_clean_app(fresh)
        self.assertTrue(all(c.value for c in fresh.checkbox))
        self.assertEqual(fresh.number_input(key="lambda_requests").value, 2000000)
        self.assertEqual(fresh.number_input(key="s3_gb").value, 500)
        self.assertEqual(fresh.metric[0].value, "$40.70")
        by_label(fresh.selectbox, "Saved scenarios").select("Legacy")
        by_label(fresh.button, "Load scenario").click().run()
        require_clean_app(fresh)
        self.assertEqual([c.value for c in fresh.checkbox], [True, False, False])
        self.assertEqual(fresh.metric[0].value, "$1.70")
        self.assertEqual(before, file_hashes())

    def test_storage_limits_and_service_selection(self):
        at = self.open_page()
        at.checkbox(key="include_EC2").uncheck().run()
        self.assertFalse(at.metric)
        self.assertTrue(at.info)
        at.checkbox(key="include_S3").check().run()
        at.number_input(key="s3_gb").set_value(51200).run()
        self.assertEqual(at.metric[0].value, "$1,177.60")
        at.number_input(key="s3_gb").set_value(51201)
        at.checkbox(key="include_Lambda").check().run()
        require_clean_app(at)
        self.assertIn("51,200", at.warning[0].value)
        self.assertFalse(at.metric)
        at.checkbox(key="include_S3").uncheck().run()
        self.assertEqual(at.metric[0].value, "$0.20")
        at.number_input(key="lambda_requests").set_value(0).run()
        self.assertEqual(at.metric[0].value, "$0.00")
        self.assertFalse(at.get("plotly_chart"))

    def test_unpriced_service_prevents_partial_total(self):
        with patch.object(FlociPricingClient, "search_products", return_value=[product()]):
            at = self.open_page()
            at.checkbox(key="include_Lambda").check().run()
            require_clean_app(at)
            self.assertIn("Lambda", at.warning[0].value)
            self.assertFalse(at.metric)
            self.assertFalse(at.dataframe)


if __name__ == "__main__":
    unittest.main(verbosity=2)
