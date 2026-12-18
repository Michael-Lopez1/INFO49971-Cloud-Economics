import json
from typing import Any
import boto3
from botocore.config import Config

class FlociPricingClient:
    """Thin Boto3 wrapper around Floci's AWS Pricing API endpoint."""

    def __init__(self, endpoint_url: str, region_name: str = "us-east-1",
                 access_key: str = "test", secret_key: str = "test"):
        self.endpoint_url = endpoint_url.rstrip("/")
        self.client = boto3.client(
            "pricing",
            endpoint_url=self.endpoint_url,
            region_name=region_name,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=Config(retries={"max_attempts": 2, "mode": "standard"},
                          connect_timeout=4, read_timeout=20),
        )

    def test_connection(self) -> dict:
        return self.client.describe_services(MaxResults=5)

    def describe_services(self, next_token=None, max_results=100):
        args = {"FormatVersion": "aws_v1", "MaxResults": max_results}
        if next_token:
            args["NextToken"] = next_token
        return self.client.describe_services(**args)

    def get_attribute_values(self, service_code: str, attribute_name: str,
                             next_token=None, max_results=100):
        args = {"ServiceCode": service_code, "AttributeName": attribute_name,
                "MaxResults": max_results}
        if next_token:
            args["NextToken"] = next_token
        return self.client.get_attribute_values(**args)

    def get_products(self, service_code: str, filters=None, next_token=None,
                     max_results=100):
        args = {"ServiceCode": service_code, "FormatVersion": "aws_v1",
                "MaxResults": max_results}
        if filters:
            args["Filters"] = filters
        if next_token:
            args["NextToken"] = next_token
        return self.client.get_products(**args)

    def search_products(self, service_code: str, filters=None, max_pages=5,
                        page_size=100):
        products, token, pages = [], None, 0
        while pages < max_pages:
            response = self.get_products(service_code, filters, token, page_size)
            products.extend(response.get("PriceList", []))
            token = response.get("NextToken")
            pages += 1
            if not token:
                break
        return products

def decode_product(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    return json.loads(raw)

def extract_price_dimensions(raw_product: Any) -> list[dict]:
    """Return one row per on-demand price dimension found in a Pricing API product."""
    product = decode_product(raw_product)
    sku = product.get("product", {}).get("sku", "")
    attrs = product.get("product", {}).get("attributes", {}) or {}
    service_code = product.get("serviceCode", "")
    product_family = product.get("product", {}).get("productFamily", "")
    terms = product.get("terms", {}).get("OnDemand", {}) or {}
    rows = []
    for term_code, term in terms.items():
        for dimension_code, dimension in (term.get("priceDimensions", {}) or {}).items():
            price = dimension.get("pricePerUnit", {}) or {}
            usd = price.get("USD")
            if usd is None:
                continue
            rows.append({
                "service_code": service_code,
                "sku": sku,
                "term_code": term_code,
                "dimension_code": dimension_code,
                "product_family": product_family,
                "description": dimension.get("description", ""),
                "unit": dimension.get("unit", ""),
                "begin_range": dimension.get("beginRange", ""),
                "end_range": dimension.get("endRange", ""),
                "unit_price": float(usd),
                "currency": "USD",
                "attributes_json": json.dumps(attrs, sort_keys=True),
                "attributes": attrs,
                "product_json": json.dumps(product, sort_keys=True),
            })
    return rows
