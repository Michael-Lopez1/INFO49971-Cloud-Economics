"""Separate local Cost Explorer responses from the reproducible classroom demo."""
from datetime import date, timedelta
from decimal import Decimal

import boto3
import pandas as pd
from botocore.config import Config

START = date(2026, 9, 1)
END = date(2026, 11, 30)
DEMO = "Simulated demo"
API = "Floci Cost Explorer API"
USAGE = "Modeled usage.csv"


def demo_billing():
    """Distribute monthly quantities over two regions and 91 days, without saving files."""
    # Rates are illustrative assumptions for both regions, not live regional quotes.
    plans = [
        ("AmazonEC2", "m5.large", "Hrs", "0.096", [30000, 34000, 40000]),
        ("AmazonS3", "Standard", "GB-Mo", "0.023", [40000, 44000, 48000]),
        ("AWSLambda", "Requests", "Requests", "0.0000002", [1000000000, 1120000000, 1280000000]),
    ]
    rows = []
    for i, month in enumerate(pd.period_range(START, END, freq="M")):
        days = pd.date_range(month.start_time, month.end_time)
        for service, usage_type, unit, price, quantities in plans:
            # Steady storage, lighter compute and request traffic on weekends.
            weights = [1 if service == "AmazonS3" else (7 if d.weekday() >= 5 else 10 + d.day % 4)
                       for d in days]
            weight_sum = sum(weights)
            for region, team, share in [("us-east-1", "E-commerce", 60), ("us-west-2", "Analytics", 40)]:
                if region == "us-west-2" and service == "AmazonS3":
                    team = "IT Operations"
                total = quantities[i] * share // 100
                used = cumulative = 0
                for day, weight in zip(days, weights):
                    cumulative += weight
                    # Cumulative rounding preserves the exact monthly usage.
                    target = total * cumulative // weight_sum
                    quantity = target - used
                    used = target
                    rows.append(dict(date=day, service=service, region=region, team=team,
                                     resource_id=f"{region}-{service}", usage_type=usage_type,
                                     quantity=quantity, unit=unit, unit_price=float(price),
                                     estimated_cost=float(Decimal(price) * quantity), source=DEMO))
    return pd.DataFrame(rows)


def floci_billing(endpoint, region, access, secret, start, end):
    client = boto3.client("ce", endpoint_url=endpoint, region_name=region,
                          aws_access_key_id=access, aws_secret_access_key=secret,
                          config=Config(connect_timeout=2, read_timeout=6, retries={"max_attempts": 1}))
    return read_costs(client, start, end)


def read_costs(client, start, end):
    """The UI end date is inclusive. GetCostAndUsage uses an exclusive end date."""
    query = dict(TimePeriod={"Start": start.isoformat(), "End": (end + timedelta(days=1)).isoformat()},
                 Metrics=["UnblendedCost", "UsageQuantity"], Granularity="DAILY",
                 GroupBy=[{"Type": "DIMENSION", "Key": key} for key in ("SERVICE", "REGION")])
    rows = []
    while True:
        result = client.get_cost_and_usage(**query)
        for period in result["ResultsByTime"]:
            day = pd.Timestamp(period["TimePeriod"]["Start"][:10])
            for group in period["Groups"]:
                service, region = group["Keys"]
                cost = group["Metrics"]["UnblendedCost"]
                usage = group["Metrics"].get("UsageQuantity", {})
                if cost["Unit"] != "USD":
                    raise ValueError("Expected USD cost records")
                amount = float(cost["Amount"])
                quantity = float(usage.get("Amount", 0))
                if amount or quantity:
                    rows.append(dict(date=day, service=service, region=region, quantity=quantity,
                                     unit=usage.get("Unit", ""), estimated_cost=amount, source=API))
        token = result.get("NextPageToken")
        if not token:
            break
        if token == query.get("NextPageToken"):
            raise ValueError("Repeated Cost Explorer page")
        query["NextPageToken"] = token
    return pd.DataFrame(rows, columns=["date", "service", "region", "quantity", "unit",
                                       "estimated_cost", "source"])
