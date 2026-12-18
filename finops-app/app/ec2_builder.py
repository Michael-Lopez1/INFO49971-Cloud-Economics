"""Infrastructure Builder and Cost Estimator for the local Streamlit dashboard."""
import plotly.express as px
import streamlit as st
from botocore.exceptions import BotoCoreError, ClientError

from config import DATA_DIR
from data_store import load_json, save_json
from estimator import CODES, catalog_for, quote

# Keep the original path and EC2 keys so existing saved scenarios remain usable.
SCENARIOS = DATA_DIR / "ec2_scenarios.json"


def load_inputs(config):
    if not isinstance(config, dict):
        raise ValueError
    services = config.get("services", ["EC2"])
    if not isinstance(services, list) or not services or any(s not in CODES for s in services):
        raise ValueError
    inputs = {"ec2_region": config["ec2_region"]}
    if not isinstance(inputs["ec2_region"], str) or not inputs["ec2_region"]:
        raise ValueError
    if "EC2" in services:
        inputs["ec2_type"] = config["ec2_type"]
        if not isinstance(inputs["ec2_type"], str) or not inputs["ec2_type"]:
            raise ValueError
    for service, key, minimum in [("EC2", "ec2_count", 1), ("EC2", "ec2_hours", 0),
                                  ("S3", "s3_gb", 0), ("Lambda", "lambda_requests", 0)]:
        if service in services:
            value = config[key]
            maximum = 744 if key == "ec2_hours" else 2**53 - 1
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError
            inputs[key] = value
    inputs.update({f"include_{s}": s in services for s in CODES})
    return inputs


def configure(services, catalogs):
    regions = sorted({region for catalog in catalogs.values() for _, region in catalog})
    if not regions:
        st.warning("No supported products found in Floci for these services.")
        return None
    config = {"services": services}
    fields = st.columns(2) if "EC2" in services else [st]
    config["ec2_region"] = fields[0].selectbox("Region", regions, key="ec2_region", accept_new_options=True)
    if "EC2" in services:
        types = list(dict.fromkeys(instance for instance, _ in catalogs["EC2"]))
        if not types:
            st.warning("No supported Linux EC2 instances found in Floci.")
            return None
        config["ec2_type"] = fields[1].selectbox("Instance type", types, key="ec2_type", accept_new_options=True)
        count, hours = st.columns(2)
        st.session_state.setdefault("ec2_hours", 730)
        config["ec2_count"] = count.number_input("Instance count", min_value=1, step=1, key="ec2_count")
        config["ec2_hours"] = hours.number_input("Monthly hours per instance", 0, 744, step=1, key="ec2_hours")
    if "S3" in services:
        st.session_state.setdefault("s3_gb", 100)
        config["s3_gb"] = st.number_input("S3 Standard · average storage (GB)", min_value=0, step=1, key="s3_gb")
    if "Lambda" in services:
        st.session_state.setdefault("lambda_requests", 1000000)
        config["lambda_requests"] = st.number_input("Lambda · monthly requests", min_value=0,
                                                    step=100000, key="lambda_requests")
    return config


def show_costs(config, rows):
    monthly = sum(row["monthly"] for row in rows)
    with st.container(border=True):
        month, year = st.columns(2)
        month.metric("Monthly estimate", f"${monthly:,.2f}")
        year.metric("Annual estimate", f"${monthly * 12:,.2f}")
        st.text(f"Average per day  ${monthly * 12 / 365:,.4f}     ·     Average per hour  ${monthly / 730:,.6f}")
        st.caption(f"Local Floci Pricing API · {config['ec2_region']} · On-Demand sample prices in USD")

    st.markdown("**Monthly cost by service**")
    st.dataframe([{"Service": r["service"], "Resources": r["resource"],
                   "Each": f"${r['each']:,.4f}", "Monthly total": f"${r['monthly']:,.2f}"}
                  for r in rows], hide_index=True, width="stretch")
    if monthly > 0:
        fig = px.pie(names=[r["service"] for r in rows], values=[float(r["monthly"]) for r in rows],
                     hole=0.55, color_discrete_sequence=["#3982ce", "#18a485", "#f0ae43"])
        fig.update_traces(textinfo="percent", hovertemplate="%{label} · $%{value:,.2f}<extra></extra>")
        fig.update_layout(height=220, margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    else:
        st.caption("No usage this month. There are no costs to distribute.")

    with st.expander("Calculations and assumptions"):
        for row in rows:
            st.text(f"{row['service']} · {row['formula']} = ${row['monthly']:,.2f}/month")
            if row["service"] == "EC2":
                hourly = config["ec2_count"] * row["rate"]
                st.text(f"EC2 while running · ${hourly:,.4f}/hour for all instances")
            elif row["service"] == "Lambda":
                st.caption("One Lambda function. Requests only, excluding execution time and memory charges.")


def render_builder(client):
    st.subheader("Infrastructure Builder & Cost Estimator")
    try:
        saved = load_json(SCENARIOS) if SCENARIOS.exists() else {}
        if not isinstance(saved, dict):
            raise ValueError
    except (OSError, ValueError):
        st.error("Could not read ec2_scenarios.json. Check the file before saving.")
        return
    if saved:
        choice, load = st.columns([3, 1], vertical_alignment="bottom")
        selected = choice.selectbox("Saved scenarios", sorted(saved))
        if load.button("Load scenario"):
            try:
                st.session_state.update(load_inputs(saved[selected]))
            except (ValueError, TypeError, KeyError):
                st.error("This saved scenario has invalid settings. Choose another scenario.")
                return
            st.session_state.ec2_name = selected

    st.session_state.setdefault("include_EC2", True)
    with st.container(horizontal=True, gap="large"):
        services = [s for s in CODES if st.checkbox(s, key=f"include_{s}")]
    if not services:
        st.info("Select at least one service to estimate its cost.")
        return
    try:
        pricing = client()
        catalogs = {s: catalog_for(s, pricing.search_products(CODES[s])) for s in services}
    except (BotoCoreError, ClientError, ValueError, TypeError, AttributeError):
        st.error("Could not read Floci pricing. Check the connection in Settings and try again.")
        return

    config = configure(services, catalogs)
    if not config:
        return
    try:
        rows = quote(config, catalogs)
    except ValueError as error:
        st.warning(str(error))
        return
    show_costs(config, rows)

    field, button = st.columns([3, 1], vertical_alignment="bottom")
    name = field.text_input("Scenario name", key="ec2_name", max_chars=80).strip()
    if button.button("Save scenario", type="primary"):
        if not name:
            st.warning("Enter a scenario name.")
        elif name in saved:
            st.warning("That name is already saved. Choose a new name to keep both versions.")
        else:
            saved[name] = config
            try:
                save_json(SCENARIOS, saved)
            except OSError:
                st.error("Could not save the scenario. Check write access to the data folder.")
                return
            st.session_state.ec2_saved = name
            st.rerun()
    if "ec2_saved" in st.session_state:
        st.success(f"Saved {st.session_state.pop('ec2_saved')}. Loading refreshes the Floci prices.")
