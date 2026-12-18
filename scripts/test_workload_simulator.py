"""Tests for the workload simulator using the dashboard container and local Floci."""
import sys
import unittest
from decimal import Decimal
from unittest.mock import patch

from botocore.exceptions import EndpointConnectionError

from smoke_test import APP, AppTest, file_hashes, metric, page, require_clean_app

sys.path.insert(0, str(APP.parent))
from pricing_client import FlociPricingClient
from workload_simulator import simulate


class WorkloadTests(unittest.TestCase):
    def open_page(self):
        before = file_hashes()
        self.addCleanup(lambda: self.assertEqual(file_hashes(), before))
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Workload Simulator")
        return at

    def test_capacity_boundary_and_zero(self):
        catalog = {("m5.large", "us-east-1"): {(Decimal("0.096"), Decimal("Infinity"))}}
        for requests, count in [(0, 0), (1, 1), (2500000, 1), (2500001, 2), (25000000, 10)]:
            fleet, monthly, _ = simulate(requests, 2500000, "m5.large", "us-east-1", catalog)
            self.assertEqual(fleet, count)
            self.assertEqual(monthly, count * Decimal("70.08"))
        for bad in [(-1, 2500000), (10, 0)]:
            with self.assertRaises(ValueError):
                simulate(*bad, "m5.large", "us-east-1", catalog)

    def test_live_scenarios_and_slider(self):
        at = self.open_page()
        self.assertEqual(metric(at, "Instances needed"), "2")
        self.assertEqual(metric(at, "Estimated monthly cost"), "$140.16")
        table = at.dataframe[0].value
        self.assertEqual(table["Workload"].tolist(), ["Low", "Medium", "High"])
        self.assertEqual(table["Requests"].tolist(), ["1M", "5M", "15M"])
        self.assertEqual(table["Instances"].tolist(), [1, 2, 6])
        self.assertEqual(table["Monthly cost"].tolist(), ["$70.08", "$140.16", "$420.48"])
        for volume, price in [(15.0, "$420.48"), (25.0, "$700.80"), (0.0, "$0.00")]:
            at.slider[0].set_value(volume).run()
            require_clean_app(at)
            self.assertEqual(metric(at, "Estimated monthly cost"), price)
            self.assertEqual(len(at.get("plotly_chart")), 1)

    def test_capacity_and_instance_changes(self):
        at = self.open_page()
        at.number_input[0].set_value(1.0).run()
        self.assertEqual(metric(at, "Instances needed"), "5")
        self.assertEqual(metric(at, "Estimated monthly cost"), "$350.40")
        at.selectbox[0].select("c5.large").run()
        require_clean_app(at)
        self.assertEqual(metric(at, "Estimated monthly cost"), "$310.25")
        self.assertEqual(at.dataframe[0].value["Instances"].tolist(), [1, 5, 15])
        self.assertEqual(at.dataframe[0].value["Monthly cost"].tolist(), ["$62.05", "$310.25", "$930.75"])

    def test_fixed_and_auto_scaling_same_peak_capacity(self):
        at = self.open_page()
        for volume, low, peak, fixed, auto, saved in [
            (5.0, 2, 4, "$280.32", "$175.20", "$105.12"),
            (15.0, 4, 12, "$840.96", "$420.48", "$420.48"),
            (1.0, 2, 2, "$140.16", "$140.16", "$0.00"),
            (0.0, 0, 0, "$0.00", "$0.00", "$0.00"),
        ]:
            with self.subTest(volume=volume):
                at.slider[0].set_value(volume).run()
                require_clean_app(at)
                table = at.dataframe[1].value
                self.assertEqual(table.iloc[0].tolist(), ["Fixed", peak, peak, fixed, "$0.00"])
                self.assertEqual(table.iloc[1].tolist(), ["Auto scaling", low, peak, auto, saved])

    def test_scaling_uses_selected_rate_and_rounds_up(self):
        at = self.open_page()
        at.selectbox[0].select("c5.large").run()
        at.slider[0].set_value(8.0).run()
        require_clean_app(at)
        self.assertEqual(at.dataframe[1].value.iloc[1].tolist(),
                         ["Auto scaling", 3, 7, "$248.20", "$186.15"])

    def test_missing_prices_and_connection_failure(self):
        at = self.open_page()
        with patch.object(FlociPricingClient, "search_products", return_value=[]) as search:
            at.run()
            require_clean_app(at)
            self.assertTrue(at.warning)
            self.assertFalse(at.metric)
            self.assertFalse(at.get("plotly_chart"))
            search.side_effect = EndpointConnectionError(endpoint_url="http://floci:4566")
            at.run()
            require_clean_app(at)
            self.assertTrue(at.error)
            self.assertFalse(at.metric)
            self.assertFalse(at.dataframe)


if __name__ == "__main__":
    unittest.main(verbosity=2)
