"""Exercise the running starter's UI logic without changing its sample files.

Run inside the dashboard container:
    docker compose exec -T dashboard python scripts/smoke_test.py

This uses Streamlit's AppTest API; the final browser check is separate.
"""

from __future__ import annotations

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback
from urllib.parse import urlsplit

from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app" / "streamlit_app.py"
if not APP.exists():
    APP = ROOT / "finops-app" / "app" / "streamlit_app.py"
DATA = APP.parents[1] / "data"
RESULTS: list[dict] = []


def file_hashes() -> dict[str, str]:
    return {
        str(path.relative_to(DATA)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(DATA.iterdir())
        if path.is_file() and path.suffix in {".csv", ".json"}
    }


def require_clean_app(at: AppTest) -> None:
    errors = []
    for error in at.exception:
        errors.append({
            "message": getattr(error, "message", str(error)),
            "stack_trace": list(getattr(error, "stack_trace", [])),
        })
    if errors:
        raise AssertionError(json.dumps(errors, indent=2))


def by_label(elements, label: str):
    matches = [item for item in elements if item.label == label]
    assert len(matches) == 1, f"Expected one {label!r} widget; found {len(matches)}"
    return matches[0]


def metric(at: AppTest, label: str) -> str:
    return str(by_label(at.metric, label).value)


def page(at: AppTest, name: str) -> None:
    by_label(at.sidebar.radio, "Modules").set_value(name).run(timeout=30)
    require_clean_app(at)


def check(name: str, operation) -> None:
    try:
        detail = operation()
        RESULTS.append({"check": name, "status": "passed", "detail": detail})
        print(f"PASS {name}", flush=True)
    except Exception as error:
        RESULTS.append({
            "check": name,
            "status": "failed",
            "error": str(error),
            "traceback": traceback.format_exc(limit=5),
        })
        print(f"FAIL {name}: {error}", flush=True)


def main() -> int:
    endpoint = os.environ.get("FLOCI_ENDPOINT_URL", "http://localhost:4566")
    parsed = urlsplit(endpoint)
    assert parsed.scheme == "http" and parsed.hostname in {
        "floci", "localhost", "127.0.0.1", "host.docker.internal"
    }, "Smoke tests require a local Floci endpoint"
    assert os.environ.get("AWS_ACCESS_KEY_ID", "test") == "test"
    assert os.environ.get("AWS_SECRET_ACCESS_KEY", "test") == "test"
    before = file_hashes()
    at = AppTest.from_file(str(APP), default_timeout=30)

    def overview():
        at.run(timeout=30)
        require_clean_app(at)
        assert metric(at, "Monthly spending") == "$5,200.00"
        assert metric(at, "Annual estimate") == "$62,400.00"
        assert len(at.get("plotly_chart")) == 4
        by_label(at.radio, "Data source").set_value("Modeled usage.csv").run(timeout=30)
        require_clean_app(at)
        assert metric(at, "Selected-period estimate") == "$7.03"
        assert len(at.get("plotly_chart")) >= 3
        return {item.label: item.value for item in at.metric}

    check("Executive overview and sample total", overview)

    def overview_empty_dates():
        page(at, "Executive overview")
        by_label(at.date_input, "Date range").set_value(
            (date(2026, 12, 1), date(2026, 12, 2))
        ).run(timeout=30)
        require_clean_app(at)
        assert metric(at, "Selected-period estimate") == "$0.00"
        by_label(at.date_input, "Date range").set_value(
            (date(2026, 10, 1), date(2026, 10, 6))
        ).run(timeout=30)
        require_clean_app(at)
        return "An empty date range renders zero without an exception"

    check("Overview date filtering", overview_empty_dates)

    def cost_explorer():
        page(at, "Cost Explorer")
        by_label(at.selectbox, "Data source").select("Modeled usage.csv").run(timeout=30)
        require_clean_app(at)
        assert metric(at, "Filtered estimated cost") == "$7.03"
        by_label(at.selectbox, "Group by").set_value("team").run(timeout=30)
        require_clean_app(at)
        by_label(at.multiselect, "Services").set_value(["AmazonEC2"]).run(timeout=30)
        require_clean_app(at)
        assert metric(at, "Filtered estimated cost") == "$1.95"
        by_label(at.multiselect, "Services").set_value([]).run(timeout=30)
        require_clean_app(at)
        assert metric(at, "Filtered estimated cost") == "$0.00"
        return "Team grouping, EC2-only filter ($1.95), and empty filter ($0.00)"

    check("Cost Explorer filters", cost_explorer)

    def usage():
        page(at, "Usage & tagging")
        assert at.dataframe, "Usage editor did not render"
        assert len(at.dataframe[0].value) == 10
        return "Ten sample usage rows display; no Save action invoked"

    check("Usage and tagging editor", usage)

    def allocation():
        page(at, "Cost allocation")
        assert metric(at, "Monthly cost") == "$5,200.00"
        assert abs(at.dataframe[0].value["Share (%)"].sum() - 100) < 1e-6
        by_label(at.selectbox, "Data source").select("Modeled usage.csv").run(timeout=30)
        require_clean_app(at)
        assert len(at.get("plotly_chart")) >= 2
        by_label(at.selectbox, "Allocation dimension").set_value("project").run(timeout=30)
        require_clean_app(at)
        table = at.dataframe[0].value
        assert abs(float(table["share_pct"].sum()) - 100) < 1e-6
        return "Team and project allocation render; allocation shares total 100%"

    check("Cost allocation", allocation)

    def forecasting():
        page(at, "Forecast & anomalies")
        assert len(at.get("plotly_chart")) >= 2
        assert any(item.label.startswith("Forecast total") for item in at.metric)
        by_label(at.slider, "Forecast horizon (days)").set_value(7).run(timeout=30)
        require_clean_app(at)
        assert any(item.label == "Forecast total for next 7 days" for item in at.metric)
        return "Six historical dates exercise forecast and anomaly branches; horizon changes to seven days"

    check("Forecast and anomaly screening", forecasting)

    def optimization():
        page(at, "Optimization recommendations")
        assert metric(at, "Original cost") == "$5,200.00"
        assert metric(at, "Monthly savings") == "$910.00"
        assert len(at.checkbox) == 5 and at.get("plotly_chart")
        by_label(at.selectbox, "Data source").select("Modeled usage.csv").run(timeout=30)
        require_clean_app(at)
        assert at.dataframe and not at.dataframe[0].value.empty
        assert any(item.label == "Illustrative savings opportunity" for item in at.metric)
        return {"recommendation_rows": len(at.dataframe[0].value)}

    check("Optimization recommendations", optimization)

    def budgets():
        page(at, "Budgets & alerts")
        assert metric(at, "Simulated spending") == "$5,200.00"
        assert any(item.label == "Budget utilization" for item in at.metric)
        by_label(at.selectbox, "Data source").select("Modeled usage.csv").run(timeout=30)
        require_clean_app(at)
        assert by_label(at.number_input, "Monthly total budget (USD)").value == 250.0
        assert any(item.label == "Budget utilization" for item in at.metric)
        return "Total, service, and team budget inputs render; no Save action invoked"

    check("Budgets and alerts", budgets)

    def connection():
        page(at, "Settings")
        by_label(at.button, "Test Pricing API connection").click().run(timeout=40)
        require_clean_app(at)
        assert not at.error, [item.value for item in at.error]
        assert any("Connected." in item.value for item in at.success)
        return "Live local Floci Pricing API connection succeeds"

    check("Settings connection test", connection)

    def pricing():
        page(at, "Pricing catalog")
        assert not at.error, [item.value for item in at.error]
        service = by_label(at.selectbox, "Service")
        assert "EC2" in service.options, "Floci did not return the EC2 service"
        service.select("EC2").run(timeout=40)
        require_clean_app(at)
        assert not at.error, [item.value for item in at.error]
        region = by_label(at.selectbox, "Region").value
        products = at.dataframe[0].value
        assert region and not products.empty, "No matching EC2 prices"
        assert products["Service"].eq("EC2").all() and products["Region"].eq(region).all()
        assert products["Price (USD)"].str.contains("/ hour", regex=False).all()
        by_label(at.selectbox, "Configuration").select(products.iloc[0]["Configuration"]).run(timeout=30)
        require_clean_app(at)
        assert len(at.dataframe[0].value) == 1, "Configuration filter did not isolate the EC2 rate"
        return {"service_count": len(service.options), "selected_service": "EC2", "region": region,
                "price_dimension_count": len(products), "catalog_saved": False}

    check("Pricing discovery and product lookup", pricing)

    def unchanged_data():
        after = file_hashes()
        assert before == after, "Sample CSV/JSON files changed during read-only smoke checks"
        return "All sample CSV and JSON hashes remain unchanged"

    check("Sample data preserved", unchanged_data)
    failures = sum(result["status"] == "failed" for result in RESULTS)
    print(json.dumps({"checks": RESULTS, "failed": failures}, indent=2), flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
