"""Match local Floci products to the resource types supported by the builder."""
from decimal import Decimal, InvalidOperation

from pricing_client import decode_product, extract_price_dimensions

CODES = {"EC2": "AmazonEC2", "S3": "AmazonS3", "Lambda": "AWSLambda"}
UNITS = {"EC2": ("Hrs", "Hours", "Hour"), "S3": ("GB-Mo",), "Lambda": ("Requests",)}
ATTRIBUTES = {
    "EC2": {"operatingSystem": "Linux", "tenancy": "Shared", "preInstalledSw": "NA"},
    "S3": {"volumeType": "Standard", "storageClass": "General Purpose"},
    "Lambda": {"group": "AWS-Lambda-Requests"},
}


def catalog_for(service, products):
    """Match only the first flat tier. Never extend a tier beyond its upper bound."""
    catalog = {}
    for raw in products:
        product = decode_product(raw)
        details = product.get("product", {})
        attrs = details.get("attributes", {})
        if product.get("serviceCode") != CODES[service]:
            continue
        if any(attrs.get(k) != v for k, v in ATTRIBUTES[service].items()):
            continue
        if service == "EC2" and details.get("productFamily") != "Compute Instance":
            continue
        region = attrs.get("regionCode")
        resource = attrs.get("instanceType") if service == "EC2" else service
        if not region or not resource:
            continue
        rates = catalog.setdefault((resource, region), set())
        try:
            for row in extract_price_dimensions(product):
                if row["unit"] not in UNITS[service] or row["begin_range"] != "0":
                    continue
                rate = Decimal(str(row["unit_price"]))
                limit = Decimal(row["end_range"])
                if rate.is_finite() and rate > 0 and limit > 0:
                    rates.add((rate, limit))
        except (InvalidOperation, ValueError, TypeError):
            continue
    return catalog


def quote(config, catalogs):
    """Compute every selected service or reject the whole quote, without partial totals."""
    rows = []
    region = config["ec2_region"]
    for service in config["services"]:
        if service == "EC2":
            resource = config["ec2_type"]
            count, usage, unit = config["ec2_count"], config["ec2_hours"], "instance-hour"
            label = f"{count} × {resource}"
            quantity = f"{count} × {usage:,} hours"
        elif service == "S3":
            resource, label = "S3", "1 Standard bucket"
            count, usage, unit = 1, config["s3_gb"], "GB-month"
            quantity = f"{usage:,} GB-months"
        else:
            resource, label = "Lambda", "1 function"
            count, usage, unit = 1, config["lambda_requests"], "request"
            quantity = f"{usage:,} requests"

        rates = catalogs[service].get((resource, region))
        if rates is None:
            raise ValueError(f"Floci does not offer {resource} in {region}. Choose another configuration.")
        if len(rates) != 1:
            raise ValueError(f"{service} has a missing or ambiguous USD price per {unit}. No total available.")
        rate, limit = next(iter(rates))
        if count * usage > limit:
            raise ValueError(f"Floci only prices the first {limit:,f} {unit}s for {service}. Reduce usage.")
        rows.append({"service": service, "resource": label, "each": usage * rate,
                     "monthly": count * usage * rate, "rate": rate,
                     "formula": f"{quantity} × ${rate:f}/{unit}"})
    return rows
