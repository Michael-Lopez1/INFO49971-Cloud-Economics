"""Module 7. Model changes to the November Cost Explorer demo without changing usage."""
from decimal import Decimal
from math import ceil

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from billing import demo_billing
from budget_manager import load_settings

TARGET = 15
PEAK_LIMIT = 70
MONTH = "2026-11"

# Hypothetical measurements for the six monthly resource groups, not live telemetry.
UTILIZATION = {
    "us-east-1-AmazonEC2": {"instances": 60, "peak_cpu": 59, "peak_memory": 52},
    "us-west-2-AmazonEC2": {"instances": 40, "idle_hours_each": 100},
    "us-east-1-AmazonS3": {"duplicate_gb_months": 3600},
    "us-west-2-AmazonS3": {"expired_backup_gb_months": 3200},
    "us-east-1-AWSLambda": {"duplicate_requests": 120_000_000},
}


def recommend(service, unit, quantity, usage):
    """One proposal per resource. Return the change, avoided units, evidence and check."""
    if service == "AmazonEC2" and unit == "Hrs" and usage.get("instances", 0) > 0:
        fleet = usage["instances"]
        if "idle_hours_each" in usage:
            idle = usage["idle_hours_each"]
            return ("Pause idle EC2 workers", fleet * idle,
                    f"{fleet} workers idle for {idle} hours each.",
                    "Check the job schedule and test restart times before stopping workers.")
        if "peak_cpu" in usage and "peak_memory" in usage:
            cpu, memory = usage["peak_cpu"], usage["peak_memory"]
            # Maintain at least two workers and keep projected peak load at or below 70%.
            needed = max(2, ceil(fleet * max(cpu, memory) / PEAK_LIMIT))
            if 0 < max(cpu, memory) and needed < fleet:
                return ("Right-size the EC2 fleet", quantity * (fleet - needed) // fleet,
                        f"Peak CPU {cpu}% and memory {memory}%. Try {needed} of {fleet} instances with a {PEAK_LIMIT}% limit.",
                        "Load-test peak traffic and failover. Keep the original fleet if latency increases.")
    if service == "AmazonS3" and unit == "GB-Mo":
        if usage.get("duplicate_gb_months"):
            size = usage["duplicate_gb_months"]
            return ("Remove duplicate S3 files", size, f"{size:,} GB of duplicate objects.",
                    "Verify checksums, file references and recovery copies before removal.")
        if usage.get("expired_backup_gb_months"):
            size = usage["expired_backup_gb_months"]
            return ("Expire old S3 backups", size, f"{size:,} GB beyond the retention period.",
                    "Confirm retention rules and test a restore from a remaining backup.")
    if service == "AWSLambda" and unit == "Requests" and usage.get("duplicate_requests"):
        repeats = usage["duplicate_requests"]
        return ("Prevent duplicate Lambda requests", repeats, f"{repeats:,} repeated requests.",
                "Check event IDs upstream and preserve retries for failed events.")
    return None


def monthly_plan(billing, utilization):
    """Include unchanged resources in the baseline and round money once per resource."""
    month = billing[billing.date.dt.strftime("%Y-%m") == MONTH]
    records = []
    for resource, group in month.groupby("resource_id"):
        item = group.iloc[0]
        quantity = int(group.quantity.sum())
        original = int(round(group.estimated_cost.sum() * 100))
        proposal = recommend(item.service, item.unit, quantity, utilization.get(resource, {}))
        action, avoided, finding, check = proposal or ("No change", 0, "", "")
        if not 0 <= avoided <= quantity:
            raise ValueError(f"Check simulated usage for {resource}.")
        savings = round(Decimal(str(item.unit_price)) * avoided * 100)
        records.append(dict(resource=resource, team=item.team, service=item.service, region=item.region,
                            configuration=item.usage_type, unit=item.unit, quantity=quantity,
                            action=action, finding=finding, check=check, avoided=avoided,
                            original_cents=original, savings_cents=savings))
    return sorted(records, key=lambda row: row["savings_cents"], reverse=True)


def evaluate(plan, selected):
    rows = []
    for item in plan:
        included = item["resource"] in selected and item["savings_cents"] > 0
        saved = item["savings_cents"] if included else 0
        original = item["original_cents"]
        rows.append(dict(month=MONTH, source="Simulated billing and utilization", resource=item["resource"],
                         service=item["service"], region=item["region"], team=item["team"],
                         configuration=item["configuration"], unit=item["unit"], action=item["action"],
                         selected=included, before_quantity=item["quantity"],
                         after_quantity=item["quantity"] - (item["avoided"] if included else 0),
                         before_usd=original / 100, after_usd=(original - saved) / 100,
                         savings_usd=saved / 100, finding=item["finding"], validation=item["check"]))
    return pd.DataFrame(rows)


def selected_changes(plan):
    defaults = {row["resource"] for row in plan if row["savings_cents"]}
    return st.session_state.get("selected_changes", defaults)


def show_resource_comparisons(report):
    for row in report.itertuples():
        usage = UTILIZATION.get(row.resource, {})
        if "peak_cpu" not in usage or "peak_memory" not in usage or not row.after_quantity:
            continue
        # Same workload and hours per instance, spread over the selected fleet.
        peaks = [usage["peak_cpu"], usage["peak_memory"]]
        projected = [round(p * row.before_quantity / row.after_quantity, 1) for p in peaks]
        chart = go.Figure()
        for name, values, color in [("Original", peaks, "#7296C8"), ("Projected", projected, "#22AE92")]:
            chart.add_bar(name=name, x=["CPU", "Memory"], y=values, marker_color=color,
                          texttemplate="%{y:.1f}%", textposition="inside",
                          hovertemplate="%{x} · %{y:.1f}%<extra>%{fullData.name}</extra>")
        chart.add_hline(y=PEAK_LIMIT, line_dash="dot", annotation_text=f"{PEAK_LIMIT}% limit",
                        annotation_position="top left")
        chart.update_layout(title=f"{row.team} · Simulated EC2 peak utilization",
                            yaxis_range=[0, 100], yaxis_ticksuffix="%", barmode="group",
                            height=300, margin=dict(t=65, b=10, l=10, r=10),
                            legend=dict(orientation="h"))
        st.plotly_chart(chart, width="stretch")

    st.markdown("**S3 storage and backups · Monthly costs**")
    st.dataframe([
        {"Category": "Backups" if row.resource == "us-west-2-AmazonS3" else "Application files",
         "Before (GB-mo)": row.before_quantity, "After (GB-mo)": row.after_quantity,
         "Original": f"${row.before_usd:,.2f}", "Projected": f"${row.after_usd:,.2f}",
         "Savings": f"${row.savings_usd:,.2f}"}
        for row in report.itertuples() if row.service == "AmazonS3"
    ], hide_index=True, width="stretch")


def render_optimizer():
    try:
        limits, _ = load_settings()
        budget_limit = limits["Total"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        st.error("Could not read the demo budget. Check demo_budgets.json.")
        return
    st.caption("November 2026 · Simulated spending and utilization · USD per month")
    plan = monthly_plan(demo_billing(), UTILIZATION)
    summary = st.container()
    st.markdown("**Choose changes to model**")
    previous = selected_changes(plan)
    selected = set()
    for item in plan:
        if item["savings_cents"] <= 0:
            continue
        label = f"{item['action']} · ${item['savings_cents'] / 100:,.2f}"
        if st.checkbox(label, value=item["resource"] in previous,
                       key=f"opt_{item['resource']}", help=item["check"]):
            selected.add(item["resource"])
        st.caption(f"{item['team']} · {item['finding']}")

    st.session_state.selected_changes = selected
    report = evaluate(plan, selected)
    original = round(report.before_usd.sum(), 2)
    saved = round(report.savings_usd.sum(), 2)
    after = round(original - saved, 2)
    percent = 100 * saved / original if original else 0
    with summary:
        a, b, c = st.columns(3)
        a.metric("Original cost", f"${original:,.2f}")
        b.metric("Projected cost", f"${after:,.2f}")
        c.metric("Monthly savings", f"${saved:,.2f}")
        met = percent >= TARGET
        result = "met" if met else "missed"
        position = "over" if after > budget_limit else "under"
        budget = f"${abs(budget_limit - after):,.2f} {position} the ${budget_limit:,} budget" if after != budget_limit else "at budget"
        status = st.success if met and after <= budget_limit else st.warning
        status(f"{percent:.1f}% savings · {TARGET}% target {result} · {budget}")

    costs = report.groupby("service")[["before_usd", "after_usd"]].sum().sort_values("before_usd", ascending=False)
    chart = go.Figure()
    for field, name, color in [("before_usd", "Original", "#7296C8"), ("after_usd", "Projected", "#22AE92")]:
        chart.add_bar(x=costs.index, y=costs[field], name=name, marker_color=color,
                      hovertemplate="%{x} · $%{y:,.2f}<extra>%{fullData.name}</extra>")
    chart.update_layout(barmode="group", height=290, margin=dict(t=15, b=15, l=10, r=10),
                        yaxis_tickprefix="$", legend=dict(orientation="h"))
    st.plotly_chart(chart, width="stretch")
    show_resource_comparisons(report)
    with st.expander("Resource comparison and performance checks"):
        st.dataframe(report[["resource", "unit", "before_quantity", "after_quantity", "savings_usd"]],
                     hide_index=True, width="stretch", column_config={
                         "resource": "Resource", "unit": "Unit", "before_quantity": "Before",
                         "after_quantity": "After", "savings_usd": st.column_config.NumberColumn("Saved", format="$%.2f")})
        for item in plan:
            if item["resource"] in selected:
                st.markdown(f"**{item['action']}**  \n{item['check']}")
    st.download_button("Export recommendations", report.to_csv(index=False),
                       "optimization_recommendations.csv", "text/csv")
