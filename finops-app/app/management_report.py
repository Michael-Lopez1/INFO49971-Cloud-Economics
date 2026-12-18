"""Module 8. Consolidate the simulated billing month used by the optimizer."""
import pandas as pd
import plotly.express as px
import streamlit as st

from billing import demo_billing
from budget_manager import load_settings, monthly_results
from optimizer import MONTH, TARGET, UTILIZATION, evaluate, monthly_plan, selected_changes


def report_csv(metrics, charts, actions):
    rows = [(MONTH, "Summary", name, value, unit) for name, value, unit in metrics]
    for section, costs in charts.items():
        for label, amount in costs.items():
            period = label if section == "Monthly spending" else MONTH
            rows.append((period, section, label, amount, "USD"))
    for item in actions.itertuples():
        section = "Selected savings" if item.selected else "Unselected savings"
        rows.append((MONTH, section, item.action, item.savings_usd, "USD"))
    report = pd.DataFrame(rows, columns=["Month", "Section", "Item", "Value", "Unit"])
    report["Source"] = "Simulated billing and utilization"
    return report.to_csv(index=False)


def render_report():
    try:
        limits, warning = load_settings()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        st.error("Could not read demo_budgets.json. Check the saved limits.")
        return

    data = demo_billing()
    month = pd.Period(MONTH, freq="M")
    budget, _ = monthly_results(data, month.strftime("%b %Y"), limits, warning)
    plan = monthly_plan(data, UTILIZATION)
    costs = evaluate(plan, selected_changes(plan))
    spent = budget["Spent"]
    saved = round(costs.savings_usd.sum(), 2)
    percent = 100 * saved / spent if spent else 0
    metrics = [
        ("Monthly spending", spent, "USD"),
        ("Annual estimate", round(spent * 12, 2), "USD"),
        ("Monthly budget", budget["Budget"], "USD"),
        ("Budget utilization", round(budget["Used"], 2), "%"),
        ("Monthly savings", saved, "USD"),
        ("Projected spending", round(spent - saved, 2), "USD"),
        ("Savings rate", round(percent, 2), "%"),
        (f"{TARGET}% target", "Met" if percent >= TARGET else "Missed", ""),
    ]
    trend = data.groupby(data.date.dt.strftime("%Y-%m")).estimated_cost.sum().round(2)
    charts = {"Monthly spending": trend}
    for label, field in [("Service", "service"), ("Region", "region"), ("Department", "team")]:
        charts[label] = costs.groupby(field).before_usd.sum().round(2).sort_values(ascending=False)

    actions = costs[costs.action != "No change"]
    title, export = st.columns([3, 1])
    title.subheader(f"Management report · {month.strftime('%B %Y')}")
    with export:
        st.download_button("Download report CSV", report_csv(metrics, charts, actions),
                           f"management_report_{MONTH}.csv", "text/csv", width="stretch")
    for start in (0, 4):
        for col, (name, value, unit) in zip(st.columns(4), metrics[start:start + 4]):
            if unit == "USD":
                value = f"${value:,.2f}"
            elif unit == "%":
                value = f"{value:.1f}%"
            col.metric(name, value)

    for i, (label, series) in enumerate(charts.items()):
        if i % 2 == 0:
            columns = st.columns(2)
        if label == "Monthly spending":
            months = pd.PeriodIndex(series.index, freq="M").strftime("%b %Y")
            fig = px.line(x=months, y=series.values, markers=True, title=label)
        else:
            fig = px.bar(x=series.index, y=series.values, title=f"Spending by {label.lower()}")
        fig.update_traces(hovertemplate="%{x} · $%{y:,.2f}<extra></extra>")
        fig.update_layout(height=260, margin=dict(t=50, b=20, l=10, r=10),
                          xaxis_title=None, yaxis_title=None, yaxis_tickprefix="$")
        columns[i % 2].plotly_chart(fig, width="stretch")

    st.subheader("Optimization recommendations")
    st.dataframe(actions[["action", "team", "selected", "savings_usd"]], hide_index=True,
                 width="stretch", column_config={
                     "action": "Recommendation", "team": "Department", "selected": "Selected",
                     "savings_usd": st.column_config.NumberColumn("Monthly savings", format="$%.2f")})
