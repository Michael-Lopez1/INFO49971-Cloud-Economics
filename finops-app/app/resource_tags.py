"""Resource tags for the local Module 11 demo. No real AWS endpoints or deployments."""
import io
import zipfile
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from config import FLOCI_ENDPOINT

KEYS = ("Department", "Project", "Environment", "Owner", "CostCenter")
# Billing resource ID -> sample name and initial tags. Only these resources are managed.
SAMPLES = {
    "us-east-1-AmazonEC2": ("store-web", "E-commerce", "Storefront", "Production", "WebTeam", "CC1001"),
    "us-east-1-AmazonS3": ("store-assets", "E-commerce", "Storefront", "Production", "WebTeam", "CC1001"),
    "us-east-1-AWSLambda": ("checkout", "E-commerce", "Checkout", "Production", "APITeam", "CC1001"),
    "us-west-2-AmazonEC2": ("analytics", "Analytics", "Data pipeline", "Development", "DataTeam", "CC1002"),
    "us-west-2-AWSLambda": ("ingest", "Analytics", "Data pipeline", "Development", "DataTeam", ""),
    "us-west-2-AmazonS3": ("backups", "IT Operations", "Backups", "Production", "ITTeam", "CC1003"),
    "us-east-1-sandbox": ("sandbox", "", "", "", "", ""),
}
PREFIX = "info49971-demo-"


def local_clients():
    url = urlsplit(FLOCI_ENDPOINT)
    if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "floci", "host.docker.internal"}:
        raise ValueError("Tagging requires a local Floci endpoint.")
    config = Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 1},
                    s3={"addressing_style": "path"})
    return {(region, service): boto3.client(service, endpoint_url=FLOCI_ENDPOINT,
            region_name=region, aws_access_key_id="test", aws_secret_access_key="test", config=config)
            for region in ("us-east-1", "us-west-2") for service in ("ec2", "s3", "lambda")}


def tags_dict(pairs):
    return {t["Key"]: t["Value"] for t in pairs}


def tag_list(tags):
    return [{"Key": k, "Value": v} for k, v in tags.items()]


def sample_info(resource):
    region, code = resource.rsplit("-", 1)
    service = {"AmazonEC2": "ec2", "AWSLambda": "lambda", "AmazonS3": "s3", "sandbox": "s3"}[code]
    name, *values = SAMPLES[resource]
    return region, service, PREFIX + name, {k: v for k, v in zip(KEYS, values) if v}


def inventory(clients):
    """Read service inventories so resources without even one tag are visible."""
    found = {}
    for resource in SAMPLES:
        region, service, name, _ = sample_info(resource)
        api = clients[region, service]
        if service == "ec2":
            result = api.describe_instances(Filters=[{"Name": "tag:Name", "Values": [name]}])
            instances = [i for r in result["Reservations"] for i in r["Instances"]
                         if i["State"]["Name"] not in ("terminated", "shutting-down")
                         and tags_dict(i.get("Tags", [])).get("Name") == name]
            if not instances:
                continue
            if len(instances) != 1:
                raise ValueError("Ambiguous EC2 sample name")
            ref = instances[0]["InstanceId"]
            tags = tags_dict(instances[0].get("Tags", []))
        elif service == "s3":
            ref = name
            try:
                tags = tags_dict(api.get_bucket_tagging(Bucket=ref)["TagSet"])
            except ClientError as exc:
                code = exc.response["Error"]["Code"]
                if code == "NoSuchBucket":
                    continue
                if code != "NoSuchTagSet":
                    raise
                tags = {}
        else:
            functions = api.list_functions()["Functions"]
            ref = next((f["FunctionArn"] for f in functions if f["FunctionName"] == name), None)
            if not ref:
                continue
            tags = api.list_tags(Resource=ref).get("Tags", {})
        found[resource] = {"ref": ref, "tags": tags}
    return found


def create_missing(clients, found):
    """Create only absent samples. Existing tags and other resources are untouched."""
    for resource in SAMPLES:
        if resource in found:
            continue
        region, service, name, tags = sample_info(resource)
        api = clients[region, service]
        if service == "ec2":
            api.run_instances(ImageId="ami-0123456789abcdef0", InstanceType="m5.large", MinCount=1, MaxCount=1,
                              TagSpecifications=[{"ResourceType": "instance", "Tags": tag_list(dict(tags, Name=name))}])
        elif service == "s3":
            options = {} if region == "us-east-1" else {"CreateBucketConfiguration": {"LocationConstraint": region}}
            api.create_bucket(Bucket=name, **options)
            if tags:
                api.put_bucket_tagging(Bucket=name, Tagging={"TagSet": tag_list(tags)})
        else:
            # Floci needs a valid package to represent a function. It is never invoked.
            code = io.BytesIO()
            with zipfile.ZipFile(code, "w") as archive:
                archive.writestr("demo.py", "def handler(event, context): return None")
            api.create_function(FunctionName=name, Runtime="python3.12", Handler="demo.handler",
                                Role="arn:aws:iam::000000000000:role/info49971",
                                Code={"ZipFile": code.getvalue()}, Tags=tags)


def update_tags(clients, resource, found, values):
    """Update only the five assignment keys on one existing demo resource."""
    region, service, _, _ = sample_info(resource)
    api = clients[region, service]
    ref = found[resource]["ref"]
    tags = {k: values[k].strip() for k in KEYS}
    if not all(tags.values()):
        raise ValueError("Complete all five tags before saving.")
    if service == "ec2":
        api.create_tags(Resources=[ref], Tags=tag_list(tags))
    elif service == "s3":
        merged = {**found[resource]["tags"], **tags}
        api.put_bucket_tagging(Bucket=ref, Tagging={"TagSet": tag_list(merged)})
    else:
        api.tag_resource(Resource=ref, Tags=tags)
    return tags
