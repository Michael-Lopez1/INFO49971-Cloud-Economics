"""Module 6: turn monthly demand into an illustrative EC2 fleet and cost."""
import plotly.graph_objects as go
import streamlit as st
from botocore.exceptions import BotoCoreError, ClientError

from estimator import CODES, catalog_for, quote

HOURS = 730
MILLION = 1_000_000
MAX_REQUESTS = 25 * MILLION
SCENARIOS = {"Low": MILLION, "Medium": 5 * MILLION, "High": 15 * MILLION}


def simulate(requests, capacity, instance, region, catalog):
    if requests < 0 or capacity <= 0:
        raise ValueError("Requests must be nonnegative and capacity must be positive.")
    count = (requests + capacity - 1) // capacity
    config = dict(services=["EC2"], ec2_type=instance, ec2_region=region,
                  ec2_count=count, ec2_hours=HOURS)
    row = quote(config, {"EC2": catalog})[0]
    return count, row["monthly"], row["rate"]


def scaling_comparison(requests, capacity, price_for):
    """Half the month's traffic in 25% of hours, the rest in 75%."""
    # Preserve two instances for availability whenever the application is active.
    minimum = 2 * capacity if requests else 0
    peak, fixed, _ = price_for(max(minimum, requests * 2))
    off_peak, low_cost, _ = price_for(max(minimum, (requests * 2 + 2) // 3))
    scaled = (fixed + 3 * low_cost) / 4
    return peak, off_peak, fixed, scaled


def cost_chart(requests, capacity, monthly, price_for):
    # A new instance is needed on the first request beyond each capacity limit.
    points = [0, *range(1, MAX_REQUESTS + 1, capacity), MAX_REQUESTS]
    chart = go.Figure()
    chart.add_scatter(x=[p / MILLION for p in points],
                      y=[float(price_for(p)[1]) for p in points],
                      mode="lines", line=dict(shape="hv", color="#549BEE", width=3),
                      hoverinfo="skip")
    chart.add_scatter(x=[requests / MILLION], y=[float(monthly)], mode="markers",
                      marker=dict(size=12, color="#FF994F"),
                      hovertemplate="%{x:g}M requests · $%{y:,.2f}<extra></extra>")
    chart.update_layout(height=290, margin=dict(t=15, b=15, l=10, r=15), showlegend=False,
                        xaxis_title="Monthly requests (millions)", yaxis_title="Monthly cost (USD)",
                        yaxis_tickprefix="$", yaxis_rangemode="tozero")
    return chart


def render_workload(client):
    st.subheader("Workload Simulator")
    try:
        catalog = catalog_for("EC2", client().search_products(CODES["EC2"]))
    except (BotoCoreError, ClientError, ValueError, TypeError, AttributeError):
        st.error("Could not retrieve EC2 prices from Floci. Check the connection in Settings.")
        return
    if not catalog:
        st.warning("Floci returned no supported Linux EC2 products.")
        return

    regions = sorted({region for _, region in catalog})
    region = regions[0] if len(regions) == 1 else st.selectbox("Region", regions)
    types = sorted(name for name, location in catalog if location == region)
    left, right = st.columns(2)
    instance = left.selectbox("EC2 instance type", types,
                              index=types.index("m5.large") if "m5.large" in types else 0)
    capacity_m = right.number_input("Capacity per instance (million requests/month)",
                                    min_value=0.5, max_value=25.0, value=2.5, step=0.5,
                                    help="An assumed workload capacity for this simulation. Adjust it for your application.")
    traffic_m = st.slider("Monthly requests (millions)", 0.0, 25.0, 5.0, 0.5, format="%.1fM")
    capacity = round(capacity_m * MILLION)
    requests = round(traffic_m * MILLION)

    def price_for(volume):
        return simulate(volume, capacity, instance, region, catalog)

    try:
        count, monthly, rate = price_for(requests)
        rows = []
        for label, volume in SCENARIOS.items():
            fleet, cost, _ = price_for(volume)
            rows.append({"Workload": label, "Requests": f"{volume // MILLION}M",
                         "Instances": fleet, "Monthly cost": f"${cost:,.2f}"})
        chart = cost_chart(requests, capacity, monthly, price_for)
        peak, off_peak, fixed, scaled = scaling_comparison(requests, capacity, price_for)
    except ValueError as error:
        st.warning(str(error))
        return

    fleet_col, cost_col = st.columns(2)
    fleet_col.metric("Instances needed", count)
    cost_col.metric("Estimated monthly cost", f"${monthly:,.2f}")
    st.text(f"{count} × {HOURS} hours × ${rate:f}/hour = ${monthly:,.2f}/month")
    st.dataframe(rows, hide_index=True, width="stretch")
    st.plotly_chart(chart, width="stretch", config={"displayModeBar": False})

    st.markdown("**Fixed vs. auto scaling · Simulated 2× peak demand**")
    st.dataframe([
        {"EC2 fleet": strategy, "Off-peak (75% of hours)": low,
         "Peak (25% of hours)": peak, "Monthly cost": f"${cost:,.2f}",
         "Monthly savings": f"${fixed - cost:,.2f}"}
        for strategy, low, cost in [("Fixed", peak, fixed), ("Auto scaling", off_peak, scaled)]
    ], hide_index=True, width="stretch")
