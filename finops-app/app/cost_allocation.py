"""Module 11: allocate simulated monthly costs using tags read from local Floci."""
import pandas as pd
import plotly.express as px
import streamlit as st
from botocore.exceptions import BotoCoreError, ClientError

from billing import demo_billing
from resource_tags import KEYS, SAMPLES, create_missing, inventory, local_clients, sample_info, update_tags

API_ERRORS = (BotoCoreError, ClientError, KeyError, TypeError)


def resource_report(data, month, found):
    monthly = data[data.date.dt.strftime("%b %Y") == month]
    costs = monthly.groupby("resource_id").estimated_cost.sum()
    rows = []
    for resource in sorted(set(costs.index) | set(found)):
        region, service, name, _ = sample_info(resource)
        entry = found.get(resource)
        tags = entry["tags"] if entry else {}
        required = {k: str(tags.get(k) or "").strip() for k in KEYS}
        missing = [k for k, value in required.items() if not value]
        if entry is None:
            status = "Missing resource"
        elif not tags:
            status = "Untagged"
        elif missing:
            status = "Incomplete"
        else:
            status = "Complete"
        rows.append({"Month": month, "Resource": name, "Service": service, "Region": region,
                     **required, "Status": status, "Missing tags": ", ".join(missing),
                     "Cost (USD)": round(costs.get(resource, 0.0), 2),
                     "Billing ID": resource, "Floci ID": entry["ref"] if entry else "",
                     "Source": "Simulated spending / local Floci tags"})
    return pd.DataFrame(rows)


def allocate(report, dimension):
    # Keep unassigned costs in the denominator even when a particular tag is missing.
    labels = report[dimension].replace("", "Unallocated")
    costs = report.groupby(labels)["Cost (USD)"].sum().round(2).sort_values(ascending=False)
    costs = costs[costs != 0]
    result = costs.reset_index()
    result["Share (%)"] = costs.to_numpy() * 100 / costs.sum() if costs.sum() else 0.0
    return result


def tag_editor(clients, found):
    with st.expander("View or edit resource tags"):
        names = {sample_info(r)[2]: r for r in found}
        selected = st.selectbox("Sample resource", sorted(names))
        resource = names[selected]
        current = found[resource]["tags"]
        with st.form(f"tags_{resource}"):
            values = {key: st.text_input(key, value=current.get(key, ""), max_chars=128,
                                         key=f"tag_{resource}_{key}") for key in KEYS}
            if st.form_submit_button("Save tags", type="primary"):
                try:
                    expected = update_tags(clients, resource, found, values)
                    actual = inventory(clients)[resource]["tags"]
                    if any(actual.get(k) != v for k, v in expected.items()):
                        st.error("Floci did not confirm the changes. Refresh and check the tags.")
                        return
                except ValueError as exc:
                    st.warning(str(exc))
                except API_ERRORS:
                    st.error("Could not save and verify tags. Check local Floci and try again.")
                else:
                    st.session_state.tags_saved = selected
                    st.rerun()


def render_allocation():
    try:
        clients = local_clients()
        found = inventory(clients)
    except (ValueError, *API_ERRORS):
        st.warning("Cannot read local Floci tags. Check Docker or select Modeled usage.csv.")
        return

    if len(found) < len(SAMPLES):
        st.info("Some demo resources are missing. Their spending stays unallocated.")
        if st.button("Create missing samples in Floci"):
            try:
                create_missing(clients, found)
                found = inventory(clients)
            except (ValueError, *API_ERRORS):
                st.error("Could not finish creating sample resources. Check local Floci and retry.")
                return

    data = demo_billing()
    months = data.date.dt.strftime("%b %Y").unique().tolist()
    left, right = st.columns(2)
    month = left.selectbox("Billing month", months, index=len(months) - 1, key="allocation_month")
    dimension = right.selectbox("Allocate by", list(KEYS) + ["Service", "Region"])
    report = resource_report(data, month, found)
    summary = allocate(report, dimension)
    total = report["Cost (USD)"].sum()
    st.caption("Simulated spending · Current resource tags from local Floci")
    if "tags_saved" in st.session_state:
        st.success(f"Saved and verified tags for {st.session_state.pop('tags_saved')}.")
    a, b, c = st.columns(3)
    a.metric("Monthly cost", f"${total:,.2f}")
    b.metric("Untagged", int(report.Status.eq("Untagged").sum()))
    c.metric("Incomplete", int(report.Status.eq("Incomplete").sum()))

    chart = px.bar(summary, x=dimension, y="Cost (USD)", text=[f"${v:,.2f}" for v in summary["Cost (USD)"]])
    chart.update_layout(height=275, margin=dict(t=15, b=15), xaxis_title=None,
                        yaxis_title=None, yaxis_tickprefix="$")
    st.plotly_chart(chart, width="stretch", config={"displayModeBar": False})
    st.dataframe(summary, hide_index=True, width="stretch", column_config={
        "Cost (USD)": st.column_config.NumberColumn(format="$%.2f"),
        "Share (%)": st.column_config.NumberColumn(format="%.1f%%")})

    problems = report[report.Status != "Complete"]
    st.markdown("**Tag checks**")
    if problems.empty:
        st.success("All sample resources have the five required tags.")
    for _, row in problems.iterrows():
        label = row["Resource"]
        if row["Status"] == "Untagged":
            st.warning(f"{label} has no tags.")
        elif row["Status"] == "Incomplete":
            st.warning(f"{label} is missing {row['Missing tags']}.")
        else:
            st.warning(f"{label} was not found in Floci.")
    if found:
        tag_editor(clients, found)
    report.insert(1, "Allocated by", dimension)
    report.insert(2, "Group", report[dimension].replace("", "Unallocated"))
    report.insert(3, "Share (%)", (100 * report["Cost (USD)"] / total).round(4) if total else 0)
    st.download_button("Export allocation report", report.sort_values("Group").to_csv(index=False),
                       "cost_allocation.csv", "text/csv")
