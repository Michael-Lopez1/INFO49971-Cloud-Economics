"""Pricing Explorer integration checks. All writes go to a temporary catalog."""
import csv
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import streamlit as st
from botocore.exceptions import EndpointConnectionError

from smoke_test import APP, AppTest, by_label, file_hashes, page, require_clean_app

sys.path.insert(0, str(APP.parent))
import data_store
from pricing_client import FlociPricingClient


class PricingTests(unittest.TestCase):
    def setUp(self):
        before = file_hashes()
        self.addCleanup(lambda: self.assertEqual(file_hashes(), before))
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(data_store, "CATALOG_FILE", Path(folder) / "prices.csv"))
        self.at = self.open_catalog()

    def open_catalog(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Pricing catalog")
        self.assertFalse(at.error)
        return at

    def choose(self, field, value):
        by_label(self.at.selectbox, field).select(value).run()
        require_clean_app(self.at)
        self.assertFalse(self.at.error)

    def click(self, label):
        by_label(self.at.button, label).click().run()
        require_clean_app(self.at)
        self.assertFalse(self.at.error)

    def test_live_service_switch_and_export(self):
        self.assertEqual(len(self.at.dataframe[0].value), 3)
        self.choose("Configuration", "m5.large · Linux")
        self.assertEqual(self.at.dataframe[0].value["Price (USD)"].tolist(), ["$0.096 / hour"])
        self.choose("Service", "S3")
        self.assertEqual(self.at.dataframe[0].value["Price (USD)"].tolist(), ["$0.023 / GB-month"])
        self.click("Save price")
        self.click("Save price")
        self.assertEqual(len(data_store.load_catalog()), 1)
        self.choose("Service", "Lambda")
        self.assertEqual(self.at.dataframe[0].value["Price (USD)"].tolist(), ["$0.20 / 1M requests"])
        self.click("Save price")
        with patch.object(st, "download_button", wraps=st.download_button) as download:
            fresh = self.open_catalog()
            self.assertEqual(fresh.dataframe[-1].value["Service"].tolist(), ["S3", "Lambda"])
            label, payload, filename, mime = download.call_args.args
            self.assertEqual((label, filename, mime), ("Export CSV", "pricing_catalog.csv", "text/csv"))
            records = list(csv.DictReader(io.StringIO(payload)))
            self.assertEqual([r["service_code"] for r in records], ["AmazonS3", "AWSLambda"])
            self.assertEqual(float(records[1]["unit_price"]), 0.0000002)
            self.assertEqual(records[1]["unit"], "Requests")

    def test_save_all_and_refresh_one_price(self):
        self.click("Save all 3 prices")
        self.assertEqual(len(data_store.load_catalog()), 3)
        self.choose("Configuration", "t3.micro · Linux")
        self.click("Save price")
        self.assertEqual(len(data_store.load_catalog()), 3)
        self.click("Show attribute values")
        self.assertFalse(self.at.error)

    def test_reserved_commitment_and_idle_hours(self):
        self.choose("Configuration", "m5.large · Linux")
        at = self.at
        self.assertEqual(at.dataframe[1].value.iloc[0].tolist(),
                         ["m5.large", "$70.08", "$49.06", "$21.02", "$252.29"])
        by_label(at.number_input, "Hours used per month").set_value(100).run()
        require_clean_app(at)
        self.assertEqual(at.dataframe[1].value.iloc[0].tolist(),
                         ["m5.large", "$9.60", "$49.06", "-$39.46", "-$473.47"])
        by_label(at.number_input, "Assumed Reserved discount (%)").set_value(0).run()
        self.assertEqual(at.dataframe[1].value.iloc[0]["Reserved/mo"], "$70.08")
        self.choose("Service", "S3")
        self.assertFalse(at.number_input)
        self.assertEqual(len(at.dataframe), 1)

    def test_region_choices_come_from_returned_products(self):
        client = FlociPricingClient("http://floci:4566")
        products = client.search_products("AmazonEC2")
        extra = json.loads(products[0]) if isinstance(products[0], str) else products[0].copy()
        extra["product"]["attributes"]["regionCode"] = "ca-central-1"
        with patch.object(FlociPricingClient, "search_products", return_value=products[1:] + [extra]):
            self.at.run()
            self.choose("Region", "ca-central-1")
            self.assertEqual(self.at.dataframe[0].value["Region"].tolist(), ["ca-central-1"])
            self.click("Save price")
            saved = data_store.load_catalog()
            self.assertEqual(json.loads(saved.iloc[0]["attributes_json"])["regionCode"], "ca-central-1")

    def test_bad_responses_remove_previous_results(self):
        self.assertTrue(self.at.dataframe)
        with patch.object(FlociPricingClient, "search_products") as query:
            for result in ([], ["bad json"], [{"product": {}, "terms": {}}]):
                query.return_value = result
                self.at.run()
                require_clean_app(self.at)
                self.assertTrue(self.at.warning)
                self.assertFalse(self.at.dataframe)
                self.assertFalse(self.at.button)
            query.side_effect = EndpointConnectionError(endpoint_url="http://floci:4566")
            self.at.run()
            require_clean_app(self.at)
            self.assertTrue(self.at.error)
            self.assertFalse(self.at.dataframe)
            self.assertFalse(self.at.button)


if __name__ == "__main__":
    unittest.main(verbosity=2)
