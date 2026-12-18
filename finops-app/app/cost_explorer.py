"""Module 2: inspect daily spending, compare months and export filtered records."""
import pandas as pd
import plotly.express as px
import streamlit as st
from botocore.exceptions import BotoCoreError, ClientError

from billing import API, DEMO, USAGE, START, END, demo_billing, floci_billing
from config import AWS_ACCESS_KEY, AWS_REGION, AWS_SECRET_KEY, FLOCI_ENDPOINT


def comparison(previous, current):
    change = round(current - previous, 2)
    percent = f"{change / previous:+.1%}" if previous else "no baseline"
    return f"{'+' if change > 0 else '-' if change < 0 else ''}${abs(change):,.2f} ({percent})"


def compare_months(monthly):
    if len(monthly) < 2:
        st.caption("Include two months in the date range to compare spending.")
        return
    months = list(monthly.index)
    first, second, result = st.columns(3, vertical_alignment="bottom")
    before = first.selectbox("Compare from", months, index=len(months) - 2)
    after = second.selectbox("Compare to", [m for m in months if m != before],
                             index=len(months) - 2)
    change = comparison(monthly[before], monthly[after])
    result.metric("Change in spend", change)
    st.caption(f"{before} · ${monthly[before]:,.2f}   →   {after} · ${monthly[after]:,.2f}   ·   Selected dates only.")


def render_cost_explorer(usage):
    st.subheader("Cost Explorer")
    left, right = st.columns(2)
    source = left.selectbox("Data source", [DEMO, API, USAGE])
    start, end = START, END
    if source == USAGE:
        usage = usage.dropna(subset=["date"])
        if usage.empty:
            st.info("No dated usage records. Choose the simulated demo or import a usage CSV.")
            return
        start, end = usage.date.min().date(), usage.date.max().date()
    dates = right.date_input("Date range", value=(start, end), key=f"ce_dates_{source}")
    if len(dates) != 2:
        st.info("Select an end date to see the period total.")
        return
    start, end = dates

    if source == USAGE:
        data = usage.assign(source=USAGE)
        st.caption("Modeled costs from Usage & tagging · quantity × unit price in USD")
    else:
        if source == API:
            st.caption("Local Floci API · Daily unblended costs in USD, grouped by service and region")
        try:
            live = floci_billing(st.session_state.get("endpoint", FLOCI_ENDPOINT),
                                 st.session_state.get("region", AWS_REGION),
                                 st.session_state.get("access", AWS_ACCESS_KEY),
                                 st.session_state.get("secret", AWS_SECRET_KEY), start, end)
        except (ClientError, BotoCoreError, ValueError, TypeError, KeyError, AttributeError):
            st.warning("Floci Cost Explorer unavailable. Check Settings or use the simulated demo.")
            if source == API:
                return
        else:
            if source == API and live.empty:
                st.metric("Filtered estimated cost", "$0.00")
                st.info("Select Simulated demo to explore sample spending.")
                return
            if source == API:
                st.caption("Floci connected · Cost and usage records available.")
        data = demo_billing() if source == DEMO else live

    view = data[data.date.dt.date.between(start, end)].copy()
    fields = [("service", "Services"), ("region", "Regions"), ("team", "Teams")]
    fields = [(key, label) for key, label in fields if key in view]
    for col, (key, label) in zip(st.columns(len(fields)), fields):
        options = sorted(data[key].fillna("Unassigned").astype(str).unique())
        chosen = col.multiselect(label, options, default=options, key=f"ce_{source}_{key}")
        view = view[view[key].fillna("Unassigned").astype(str).isin(chosen)]

    if view.empty:
        st.metric("Filtered estimated cost", "$0.00")
        st.info("No matching records. Adjust the dates or filters.")
        return

    by_service = view.groupby(view.service.fillna("Unassigned")).estimated_cost.sum().sort_values(ascending=False)
    total, top = st.columns(2)
    total.metric("Filtered estimated cost", f"${view.estimated_cost.sum():,.2f}")
    top.metric("Highest-cost service", by_service.index[0])
    top.caption(f"${by_service.iloc[0]:,.2f} in the selected period")

    daily = view.groupby("date").estimated_cost.sum().sort_index()
    monthly = daily.groupby(daily.index.to_period("M")).sum()
    monthly.index = monthly.index.strftime("%b %Y")
    compare_months(monthly)
    left, right = st.columns(2)
    monthly_chart = px.bar(x=monthly.index.tolist(), y=monthly.values, title="Monthly spending",
                           text=[f"${v:,.2f}" for v in monthly])
    monthly_chart.update_xaxes(type="category")
    daily_chart = px.line(x=daily.index, y=daily.values, title="Daily spending", markers=len(daily) < 8)
    for col, fig in [(left, monthly_chart), (right, daily_chart)]:
        fig.update_layout(height=290, xaxis_title=None, yaxis_title=None, yaxis_tickprefix="$")
        col.plotly_chart(fig, width="stretch")

    groups = ["service", "region", "resource_id", "usage_type", "scenario", "team", "project", "environment"]
    group = st.selectbox("Group by", [g for g in groups if g in view])
    summary = view.groupby(group, as_index=False, dropna=False).estimated_cost.sum()
    summary = summary.sort_values("estimated_cost", ascending=False)
    chart = px.bar(summary, x=group, y="estimated_cost", title=f"Cost by {group.replace('_', ' ')}",
                   text=[f"${v:,.2f}" for v in summary.estimated_cost])
    chart.update_layout(height=290, xaxis_title=None, yaxis_title=None, yaxis_tickprefix="$")
    st.plotly_chart(chart, width="stretch")
    st.dataframe(summary, hide_index=True, width="stretch",
                 column_config={"estimated_cost": st.column_config.NumberColumn("Cost (USD)", format="$%.2f")})
    st.download_button("Export filtered detail", view.to_csv(index=False), "cost_explorer_export.csv", "text/csv")
