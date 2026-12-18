import json
import pandas as pd
from config import USAGE_FILE, CATALOG_FILE, BUDGET_FILE, SCENARIO_FILE

USAGE_COLUMNS = ["date","resource_id","service","description","region","usage_type",
                 "unit","quantity","unit_price","scenario","team","project",
                 "environment","owner","tags"]
CATALOG_COLUMNS = ["service_code","sku","term_code","dimension_code","product_family",
                   "description","unit","begin_range","end_range","unit_price",
                   "currency","attributes_json","product_json"]

def ensure_files():
    if not USAGE_FILE.exists():
        today = pd.Timestamp.today().normalize().strftime("%Y-%m-%d")
        rows = [
            [today,"web-ec2-01","AmazonEC2","t3.micro Linux instance","us-east-1","Instance hours","Hrs",24,0.0,"Baseline","Platform","StudentPortal","dev","team-platform","team=Platform;project=StudentPortal"],
            [today,"assets-s3-01","AmazonS3","S3 Standard storage","us-east-1","Storage","GB-Mo",100,0.0,"Baseline","Web","StudentPortal","dev","team-web","team=Web;project=StudentPortal"],
            [today,"api-lambda-01","AWSLambda","Lambda requests","us-east-1","Requests","Requests",1000000,0.0,"Baseline","API","StudentPortal","prod","team-api","team=API;project=StudentPortal"],
        ]
        pd.DataFrame(rows, columns=USAGE_COLUMNS).to_csv(USAGE_FILE, index=False)
    else:
        # Backward-compatible schema migration for existing CSVs.
        old = pd.read_csv(USAGE_FILE)
        defaults = {"team":"Unallocated","project":"Unallocated",
                    "environment":"Unspecified","owner":"Unassigned","tags":""}
        changed = False
        for col, default in defaults.items():
            if col not in old.columns:
                old[col] = default
                changed = True
        if changed:
            for col in USAGE_COLUMNS:
                if col not in old.columns: old[col] = ""
            old[USAGE_COLUMNS].to_csv(USAGE_FILE, index=False)
    if not CATALOG_FILE.exists():
        pd.DataFrame(columns=CATALOG_COLUMNS).to_csv(CATALOG_FILE, index=False)
    if not BUDGET_FILE.exists():
        BUDGET_FILE.write_text(json.dumps({"monthly_total":250.0,"services":{},
                                            "teams":{},"projects":{}},indent=2))
    if not SCENARIO_FILE.exists():
        SCENARIO_FILE.write_text(json.dumps({
            "Right-sized":{"description":"Reduce eligible usage by 25%","quantity_factor":0.75},
            "Growth":{"description":"Increase usage by 30%","quantity_factor":1.30}},indent=2))

def load_usage():
    ensure_files()
    df = pd.read_csv(USAGE_FILE)
    for c in USAGE_COLUMNS:
        if c not in df.columns: df[c] = ""
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for c in ["quantity","unit_price"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)
    df["estimated_cost"] = df["quantity"] * df["unit_price"]
    return df[USAGE_COLUMNS + ["estimated_cost"]]

def save_usage(df):
    out = df.copy()
    for c in USAGE_COLUMNS:
        if c not in out.columns: out[c] = ""
    out = out[USAGE_COLUMNS]
    out.to_csv(USAGE_FILE,index=False)

def load_catalog():
    ensure_files()
    df = pd.read_csv(CATALOG_FILE)
    for c in CATALOG_COLUMNS:
        if c not in df.columns: df[c] = ""
    if not df.empty:
        df["unit_price"] = pd.to_numeric(df["unit_price"],errors="coerce").fillna(0.0)
    return df[CATALOG_COLUMNS]

def save_catalog(df):
    for c in CATALOG_COLUMNS:
        if c not in df.columns: df[c] = ""
    df[CATALOG_COLUMNS].to_csv(CATALOG_FILE,index=False)

def load_json(path):
    ensure_files()
    return json.loads(path.read_text())

def save_json(path,obj):
    path.write_text(json.dumps(obj,indent=2))
