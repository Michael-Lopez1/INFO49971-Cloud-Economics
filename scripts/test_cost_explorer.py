"""Run inside the dashboard with python scripts/test_cost_explorer.py."""
import io
import sys
import unittest
from datetime import date
from unittest.mock import Mock, patch

import pandas as pd
import streamlit as st
from botocore.exceptions import EndpointConnectionError

from smoke_test import APP, AppTest, by_label, file_hashes, metric, page, require_clean_app

sys.path.insert(0, str(APP.parent))
import cost_explorer as ce
from billing import API, DEMO, USAGE, START, END, demo_billing, read_costs


def response(day, amount, token=None):
    group = {"Keys": ["AmazonEC2", "us-east-1"], "Metrics": {
        "UsageQuantity": {"Amount": "4", "Unit": "Hrs"},
        "UnblendedCost": {"Amount": amount, "Unit": "USD"}}}
    return {"ResultsByTime": [{"TimePeriod": {"Start": day}, "Groups": [group]}],
            "NextPageToken": token}


class CostExplorerTests(unittest.TestCase):
    def open_page(self):
        before = file_hashes()
        self.addCleanup(lambda: self.assertEqual(file_hashes(), before))
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        page(at, "Cost Explorer")
        return at

    def test_demo_totals(self):
        data = demo_billing()
        self.assertEqual(data.date.nunique(), 91)
        self.assertEqual(data.region.nunique(), 2)
        self.assertEqual(data.service.nunique(), 3)
        self.assertTrue(data.source.eq(DEMO).all())
        self.assertTrue(((data.quantity * data.unit_price - data.estimated_cost).abs() < 1e-8).all())
        self.assertEqual(data.groupby(data.date.dt.month).estimated_cost.sum().round(2).tolist(),
                         [4000, 4500, 5200])
        self.assertEqual(ce.comparison(0, 50), "+$50.00 (no baseline)")
        self.assertEqual(ce.comparison(500, 400), "-$100.00 (-20.0%)")

    def test_api_pagination_dates_and_units(self):
        client = Mock()
        client.get_cost_and_usage.side_effect = [response("2026-09-01T00:00:00Z", "1.25", "p2"),
                                                 response("2026-09-02", "2.25")]
        rows = read_costs(client, START, END)
        query = client.get_cost_and_usage.call_args.kwargs
        self.assertEqual(query["TimePeriod"], {"Start": "2026-09-01", "End": "2026-12-01"})
        self.assertEqual(query["NextPageToken"], "p2")
        self.assertEqual(rows.estimated_cost.sum(), 3.50)
        self.assertEqual(rows.quantity.sum(), 8)
        self.assertEqual(rows.unit.tolist(), ["Hrs", "Hrs"])
        self.assertTrue(rows.source.eq(API).all())

    def test_live_local_endpoint_and_original_usage(self):
        at = self.open_page()
        self.assertEqual(by_label(at.selectbox, "Data source").value, DEMO)
        self.assertFalse(any("Floci connected" in c.value or "Simulated billing" in c.value for c in at.caption))
        self.assertFalse(any(e.label == "Filters" for e in at.expander))
        self.assertEqual([m.label for m in at.multiselect], ["Services", "Regions", "Teams"])
        by_label(at.selectbox, "Data source").select(API).run()
        require_clean_app(at)
        self.assertFalse(at.warning)
        self.assertFalse(any("no spending or usage" in c.value for c in at.caption))
        self.assertNotEqual(metric(at, "Filtered estimated cost"), "$13,700.00")
        by_label(at.selectbox, "Data source").select(USAGE).run()
        require_clean_app(at)
        self.assertEqual(metric(at, "Filtered estimated cost"), "$7.03")
        self.assertEqual(metric(at, "Highest-cost service"), "AmazonS3")

    def test_comparison_region_filter_and_export(self):
        at = self.open_page()
        self.assertEqual(metric(at, "Filtered estimated cost"), "$13,700.00")
        self.assertEqual(metric(at, "Highest-cost service"), "AmazonEC2")
        self.assertEqual(metric(at, "Change in spend"), "+$700.00 (+15.6%)")
        self.assertEqual(len(at.get("plotly_chart")), 3)
        by_label(at.selectbox, "Compare from").select("Sep 2026").run()
        self.assertEqual(metric(at, "Change in spend"), "+$1,200.00 (+30.0%)")
        by_label(at.selectbox, "Group by").select("region").run()
        self.assertEqual(at.dataframe[0].value.estimated_cost.round(2).tolist(), [8220, 5480])
        by_label(at.multiselect, "Regions").set_value(["us-west-2"])
        by_label(at.date_input, "Date range").set_value((date(2026, 11, 1), END))
        with patch.object(st, "download_button", wraps=st.download_button) as download:
            at.run()
            require_clean_app(at)
            self.assertEqual(metric(at, "Filtered estimated cost"), "$2,080.00")
            csv = pd.read_csv(io.StringIO(download.call_args.args[1]))
            self.assertEqual(csv.source.unique().tolist(), [DEMO])
            self.assertEqual(csv.region.unique().tolist(), ["us-west-2"])
            self.assertEqual(csv.date.nunique(), 30)
            self.assertAlmostEqual(csv.estimated_cost.sum(), 2080)
        by_label(at.multiselect, "Services").set_value([]).run()
        require_clean_app(at)
        self.assertEqual(metric(at, "Filtered estimated cost"), "$0.00")
        self.assertFalse(at.get("download_button"))

    def test_api_records_and_offline_demo_stay_separate(self):
        client = Mock()
        client.get_cost_and_usage.return_value = response("2026-11-15", "42.30")
        with patch.object(ce, "floci_billing", return_value=read_costs(client, START, END)) as fetch:
            at = self.open_page()
            self.assertEqual(metric(at, "Filtered estimated cost"), "$13,700.00")
            by_label(at.selectbox, "Data source").select(API).run()
            self.assertEqual(metric(at, "Filtered estimated cost"), "$42.30")
            fetch.side_effect = EndpointConnectionError(endpoint_url="http://floci:4566")
            at.run()
            require_clean_app(at)
            self.assertTrue(at.warning)
            self.assertFalse(at.metric)
            by_label(at.selectbox, "Data source").select(DEMO).run()
            self.assertTrue(at.warning)
            self.assertEqual(metric(at, "Filtered estimated cost"), "$13,700.00")


if __name__ == "__main__":
    unittest.main(verbosity=2)
