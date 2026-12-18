"""Module 9: monthly demo limits mirrored to the project's local Floci emulator."""
import json
from urllib.parse import urlsplit

import boto3
import streamlit as st
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from billing import demo_billing
from config import AWS_ACCESS_KEY, AWS_REGION, AWS_SECRET_KEY, DATA_DIR, FLOCI_ENDPOINT

SETTINGS = DATA_DIR / "demo_budgets.json"
DEFAULTS = {"Total": 5000, "E-commerce": 2700, "Analytics": 1700, "IT Operations": 600}
PREFIX = "INFO49971-Demo-"
API_ERRORS = (BotoCoreError, ClientError, ValueError, KeyError, TypeError)


def load_settings():
    if not SETTINGS.exists():
        return DEFAULTS.copy(), 80
    saved = json.loads(SETTINGS.read_text())
    limits, warning = saved["limits"], saved["warning"]
    if set(limits) != set(DEFAULTS) or any(type(v) is not int or v < 1 for v in limits.values()):
        raise ValueError("Invalid monthly limits")
    if type(warning) is not int or not 1 <= warning <= 99:
        raise ValueError("Invalid warning threshold")
    return limits, warning


def local_budgets():
    # Keep write operations on the assignment endpoint, independent of Pricing settings.
    if urlsplit(FLOCI_ENDPOINT).hostname not in ("floci", "localhost", "127.0.0.1", "host.docker.internal"):
        raise ValueError("Expected a local Floci endpoint")
    options = dict(endpoint_url=FLOCI_ENDPOINT, region_name=AWS_REGION,
                   aws_access_key_id=AWS_ACCESS_KEY, aws_secret_access_key=AWS_SECRET_KEY,
                   config=Config(connect_timeout=2, read_timeout=4, retries={"max_attempts": 1}))
    account = boto3.client("sts", **options).get_caller_identity()["Account"]
    return boto3.client("budgets", **options), account


def sync_limits(client, account, limits, *, save=False, prefix=PREFIX):
    """Read only the four project budgets. Create or update only on explicit save."""
    synced = True
    for department, limit in limits.items():
        name = prefix + department
        spec = dict(BudgetName=name, BudgetType="COST", TimeUnit="MONTHLY",
                    BudgetLimit={"Amount": str(limit), "Unit": "USD"})
        if department != "Total":
            spec["CostFilters"] = {"TagKeyValue": [f"user:Department${department}"]}
        args = dict(AccountId=account, BudgetName=name)
        try:
            existing = client.describe_budget(**args)["Budget"]
        except ClientError as error:
            if error.response["Error"]["Code"] != "NotFoundException":
                raise
            existing = None
        if save:
            if existing is None:
                client.create_budget(AccountId=account, Budget=spec)
            else:
                client.update_budget(AccountId=account, NewBudget=spec)
            existing = client.describe_budget(**args)["Budget"]
        if (not existing or existing["TimeUnit"] != "MONTHLY" or existing["BudgetType"] != "COST"
                or existing["BudgetLimit"]["Unit"] != "USD"
                or float(existing["BudgetLimit"]["Amount"]) != limit
                or existing.get("CostFilters", {}) != spec.get("CostFilters", {})):
            synced = False
    return synced


def performance(spent, limit, warning):
    cents = round(spent * 100)
    cap = limit * 100
    if cents > cap:
        status = "Exceeded"
    elif cents == cap:
        status = "Reached"
    elif cents * 100 >= warning * cap:
        status = "Warning"
    else:
        status = "Normal"
    return {"Budget": limit, "Spent": cents / 100, "Remaining": (cap - cents) / 100,
            "Used": cents * 100 / cap, "Status": status}


def monthly_results(data, month, limits, warning):
    selected = data[data.date.dt.strftime("%b %Y") == month]
    spend = selected.groupby("team").estimated_cost.sum()
    total = performance(selected.estimated_cost.sum(), limits["Total"], warning)
    departments = [{"Department": team, **performance(spend.get(team, 0), limits[team], warning)}
                   for team in DEFAULTS if team != "Total"]
    return total, departments


def render_budgets():
    try:
        limits, warning = load_settings()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        st.error("Could not read demo_budgets.json. Check the saved limits.")
        return

    data = demo_billing()
    months = data.date.dt.strftime("%b %Y").unique().tolist()
    month = st.selectbox("Billing month", months, index=len(months) - 1)
    summary = st.container()
    with st.container():
        st.markdown("**Edit monthly budgets**")
        with st.form("demo_limits"):
            new = {}
            left, right = st.columns(2)
            new["Total"] = left.number_input("Overall budget (USD)", 1, value=limits["Total"], step=100)
            threshold = right.number_input("Warn at (%)", 1, 99, warning)
            for col, team in zip(st.columns(3), list(DEFAULTS)[1:]):
                new[team] = col.number_input(f"{team} (USD)", 1, value=limits[team], step=50)
            save = st.form_submit_button("Save budgets", type="primary")
            if save:
                try:
                    SETTINGS.write_text(json.dumps({"limits": new, "warning": threshold}, indent=2))
                    limits, warning = new, threshold
                except OSError:
                    save = False
                    st.error("Could not save budget settings. Check the data folder.")
        allocated = sum(limits.values()) - limits["Total"]
        if allocated != limits["Total"]:
            st.info(f"Department limits total ${allocated:,}. The overall budget is tracked separately.")

    total, departments = monthly_results(data, month, limits, warning)
    with summary:
        a, b, c = st.columns(3)
        a.metric("Monthly budget", f"${total['Budget']:,}")
        b.metric("Simulated spending", f"${total['Spent']:,.2f}")
        c.metric("Budget utilization", f"{total['Used']:.1f}%")
        st.progress(min(1.0, total["Used"] / 100))
        balance = total["Remaining"]
        if balance < 0:
            st.error(f"Budget exceeded by ${-balance:,.2f}.")
        elif balance == 0:
            st.warning("Budget reached. No funds remaining.")
        else:
            show = st.warning if total["Status"] == "Warning" else st.success
            show(f"{total['Status']} · ${balance:,.2f} remaining.")

        st.markdown("**Department budgets**")
        colors = {"Normal": "green", "Warning": "orange", "Reached": "orange", "Exceeded": "red"}
        for row in departments:
            status = row["Status"]
            with st.container(border=True):
                st.markdown(f"**{row['Department']}**  :{colors[status]}-badge[{status}]")
                amount = abs(row["Remaining"])
                position = "over" if row["Remaining"] < 0 else "remaining"
                st.text(f"${row['Spent']:,.2f} of ${row['Budget']:,}  ·  {row['Used']:.1f}%  ·  ${amount:,.2f} {position}")

        try:
            synced = sync_limits(*local_budgets(), limits, save=save)
            if not synced:
                st.warning("Using local limits. Save budgets to sync them to Floci.")
        except API_ERRORS:
            st.warning("Floci budgets unavailable. Using local limits. Save again to sync when connected.")
        if save:
            st.success("Budget settings saved locally.")
