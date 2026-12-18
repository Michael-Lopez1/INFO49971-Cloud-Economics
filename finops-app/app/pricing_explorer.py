"""Module 1: browse current Floci prices and save selected rows for analysis."""
import json
import math
from decimal import Decimal

import pandas as pd
import streamlit as st
from botocore.exceptions import BotoCoreError, ClientError

from data_store import CATALOG_COLUMNS, load_catalog, save_catalog
from estimator import catalog_for
from pricing_client import extract_price_dimensions

NAMES = {"AmazonEC2": "EC2", "AmazonS3": "S3", "AWSLambda": "Lambda"}
API_ERRORS = (BotoCoreError, ClientError, ValueError, TypeError, AttributeError)


def configuration(row):
    attrs = row["attributes"]
    if attrs.get("instanceType"):
        return " · ".join(filter(None, [attrs["instanceType"], attrs.get("operatingSystem")]))
    if attrs.get("group") == "AWS-Lambda-Requests":
        return "Requests"
    return attrs.get("volumeType") or attrs.get("group") or row["product_family"] or row["sku"]


def rate_label(row):
    price = Decimal(str(row["unit_price"]))
    if not price.is_finite() or price <= 0:
        return "Unavailable"
    if row["unit"] == "Requests":
        return f"${price * 1000000:,.2f} / 1M requests"
    unit = {"Hrs": "hour", "GB-Mo": "GB-month"}.get(row["unit"], row["unit"])
    return f"${price:f} / {unit}"


def price_table(rows):
    return pd.DataFrame([{
        "Service": NAMES.get(r["service_code"], r["service_code"]),
        "Region": r["attributes"].get("regionCode", "Unknown"),
        "Configuration": configuration(r),
        "Price (USD)": rate_label(r),
    } for r in rows])


def compare_ec2(rows, region):
    catalog = catalog_for("EC2", [row["product_json"] for row in rows])
    if not catalog:
        return
    st.markdown("**EC2 · On-Demand vs. simulated 1-year Reserved**")
    left, right = st.columns(2)
    hours = left.number_input("Hours used per month", 0, 730, 730)
    discount = right.number_input("Assumed Reserved discount (%)", 0, 99, 30)
    comparison = []
    for (instance, location), rates in sorted(catalog.items()):
        if location != region or len(rates) != 1:
            continue
        rate, limit = next(iter(rates))
        if limit < 730:
            continue
        # The commitment covers the entire year, including idle hours.
        demand = rate * hours
        reserved = rate * 730 * (100 - discount) / 100
        difference = demand - reserved
        sign = "-" if difference < 0 else ""
        comparison.append({"Instance": instance, "On-Demand/mo": f"${demand:,.2f}",
                           "Reserved/mo": f"${reserved:,.2f}",
                           "Savings/mo": f"{sign}${abs(difference):,.2f}",
                           "Savings/year": f"{sign}${abs(difference) * 12:,.2f}"})
    if comparison:
        st.dataframe(comparison, hide_index=True, width="stretch")
    else:
        st.warning("No single EC2 hourly rate covers the full commitment.")


def current_prices(client):
    services = client.describe_services().get("Services", [])
    codes = {NAMES.get(s["ServiceCode"], s["ServiceCode"]): s["ServiceCode"] for s in services}
    if not codes:
        st.warning("Floci returned no pricing services. Check the connection in Settings.")
        return
    service, region_field, config_field = st.columns(3)
    name = service.selectbox("Service", list(codes))
    code = codes[name]
    # Rebuild the results on every selection. Never save a previous query's rows.
    rows = []
    for product in client.search_products(code):
        try:
            dimensions = extract_price_dimensions(product)
        except (ValueError, TypeError, AttributeError):
            continue
        for row in dimensions:
            if (row["service_code"] == code and row["attributes"].get("regionCode")
                    and row["unit"] and row["sku"] and row["dimension_code"]
                    and math.isfinite(row["unit_price"]) and row["unit_price"] > 0):
                rows.append(row)
    if not rows:
        st.warning(f"No usable On-Demand prices in USD for {name}. Try another service.")
        return

    regions = sorted({r["attributes"]["regionCode"] for r in rows})
    region = region_field.selectbox("Region", regions, accept_new_options=True, key=f"region_{code}")
    rows = [r for r in rows if r["attributes"]["regionCode"] == region]
    if not rows:
        st.warning(f"No {name} prices for this region. Available in Floci: {', '.join(regions)}.")
        return
    configs = sorted({configuration(r) for r in rows})
    options = ["All"] + configs if len(configs) > 1 else configs
    selected = config_field.selectbox("Configuration", options, key=f"config_{code}_{region}")
    if selected != "All":
        rows = [r for r in rows if configuration(r) == selected]
    if not rows:
        st.warning("No prices match this configuration. Choose another option.")
        return

    st.dataframe(price_table(rows), hide_index=True, width="stretch")
    if code == "AmazonS3":
        st.caption("Standard storage only. Check the tier limits in the pricing details.")
    if st.button("Save price" if len(rows) == 1 else f"Save all {len(rows)} prices",
                 type="primary", key=f"save_{code}_{region}_{selected}"):
        new = pd.DataFrame(rows, columns=CATALOG_COLUMNS)
        saved = load_catalog()
        combined = pd.concat([saved, new], ignore_index=True) if not saved.empty else new
        save_catalog(combined.drop_duplicates(["sku", "dimension_code"], keep="last"))
        st.success(f"Saved {name} pricing for {region}.")

    with st.expander("Pricing details"):
        for row in rows:
            st.text(row["description"])
            st.json(json.loads(row["product_json"]), expanded=False)
        attrs = next(s.get("AttributeNames", []) for s in services if s["ServiceCode"] == code)
        if attrs:
            attr = st.selectbox("Product attribute", attrs, key=f"attribute_{code}")
            if st.button("Show attribute values"):
                values = client.get_attribute_values(code, attr).get("AttributeValues", [])
                st.write([v["Value"] for v in values] or "No values returned.")
    if code == "AmazonEC2":
        compare_ec2(rows, region)


def render_pricing(client):
    st.subheader("Pricing Explorer")
    st.caption("Local Floci Pricing API · On-Demand sample prices in USD")
    try:
        current_prices(client())
    except API_ERRORS:
        st.error("Could not retrieve prices from Floci. Test the connection in Settings.")
    except OSError:
        st.error("Could not save prices. Check access to the data folder.")

    st.markdown("**Saved prices**")
    try:
        saved = load_catalog()
        if saved.empty:
            st.caption("Save a price above to keep it here for later analysis.")
            return
        records = saved.to_dict("records")
        for row in records:
            row["attributes"] = json.loads(row["attributes_json"])
        st.dataframe(price_table(records), hide_index=True, width="stretch")
        st.download_button("Export CSV", saved.to_csv(index=False), "pricing_catalog.csv", "text/csv")
    except (OSError, ValueError, TypeError, AttributeError):
        st.error("Cannot read saved prices. Check pricing_catalog.csv.")
