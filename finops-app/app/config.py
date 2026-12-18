from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

FLOCI_ENDPOINT = os.getenv("FLOCI_ENDPOINT_URL", "http://localhost:4566")
AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
AWS_ACCESS_KEY = os.getenv("AWS_ACCESS_KEY_ID", "test")
AWS_SECRET_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "test")

USAGE_FILE = DATA_DIR / "usage.csv"
CATALOG_FILE = DATA_DIR / "pricing_catalog.csv"
BUDGET_FILE = DATA_DIR / "budgets.json"
SCENARIO_FILE = DATA_DIR / "scenarios.json"
