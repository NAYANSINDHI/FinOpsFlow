"""
FinOpsFlow - small sample data generator (~2,000 billing rows)

Creates three raw datasets (CSV + Parquet) in data/raw/:
  aws/aws_cur_sample        -> AWS CUR 2.0-style line items   (~1,180 rows)
  azure/azure_cost_sample   -> Azure cost export-style rows   (~810 rows)
  telemetry/daily_active_users -> DAU + API calls per tier    (270 rows)

Planted story for the demo:
  From ANOMALY_DATE the Payments RDS database and Payments EC2 API get ~40% more
  expensive (bad deployment / resize) while DAU stays normal -> cost per premium user jumps.

Run from repo root:  python generators/generate_sample.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------- config ----------------
SEED = 42
START = pd.Timestamp("2026-09-01")
DAYS = 90                       # 2026-09-01 .. 2026-11-29
ANOMALY_DAY = 60                # index 60 = 2026-10-31
ANOMALY_FACTOR = 1.40
SP_DISCOUNT = 0.72              # Savings Plan effective cost = 72% of on-demand
AZ_RESERVATION_DISCOUNT = 0.60  # Reserved VM effective price = 60% of PAYG
GST_RATE = 0.18                 # monthly tax line on AWS usage accounts
MONTHLY_CREDIT = -50.0          # promotional credit per month (prod account)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw"

rng = np.random.default_rng(SEED)
dates = pd.date_range(START, periods=DAYS, freq="D")
ANOMALY_DATE = dates[ANOMALY_DAY]


def traffic(i: int, d: pd.Timestamp) -> float:
    """User-driven load: slow growth + weekend dip."""
    weekend = 0.8 if d.dayofweek >= 5 else 1.0
    return (1 + 0.002 * i) * weekend


def qty_for(r: dict, i: int, d: pd.Timestamp) -> float:
    kind = r["kind"]
    if kind == "hourly":            # always-on resource
        return 24.0
    if kind == "variable":          # e.g. ML jobs, random hours per day
        return float(rng.uniform(*r["range"]))
    if kind == "traffic":           # requests / GB transfer follow users
        return r["qty"] * traffic(i, d) * rng.normal(1, 0.03)
    if kind == "storage":           # GB stored, grows steadily, daily share of GB-month
        return r["qty"] * (1 + 0.003 * i) / 30
    raise ValueError(kind)


# ---------------- AWS ----------------
AWS_PAYER = "111111111111"
AWS_ACC = {"prod": "222222222222", "staging": "333333333333", "dev": "444444444444"}


def tags(team, env, tier):
    return {"team": team, "env": env, "tier": tier}


AWS_RESOURCES = [
    # name, product_code, servicecode, region, usage_type, rate, kind, account, extras
    dict(rid="i-0a1payments01", code="AmazonEC2", svc="AmazonEC2", region="ap-south-1",
         utype="APS3-BoxUsage:m5.xlarge", rate=0.192, kind="hourly", acc="prod",
         tags=tags("Payments", "prod", "premium"), sp=True, anomaly=True),
    dict(rid="i-0b2search01", code="AmazonEC2", svc="AmazonEC2", region="ap-south-1",
         utype="APS3-BoxUsage:c5.2xlarge", rate=0.34, kind="hourly", acc="prod",
         tags=tags("Search", "prod", "free"), sp=True),
    dict(rid="i-0c3mltrain01", code="AmazonEC2", svc="AmazonEC2", region="us-east-1",
         utype="BoxUsage:g4dn.xlarge", rate=0.526, kind="variable", range=(6, 20), acc="prod",
         tags=tags("ML", "prod", "enterprise")),
    dict(rid="i-0d4bastion01", code="AmazonEC2", svc="AmazonEC2", region="ap-south-1",
         utype="APS3-BoxUsage:t3.medium", rate=0.0416, kind="hourly", acc="prod",
         tags=tags("Platform", "prod", "shared")),
    dict(rid="i-0e5stagingapp", code="AmazonEC2", svc="AmazonEC2", region="ap-south-1",
         utype="APS3-BoxUsage:m5.large", rate=0.096, kind="hourly", acc="staging",
         tags=tags("Platform", "staging", "shared")),
    dict(rid="arn:aws:rds:ap-south-1:222222222222:db:payments-db", code="AmazonRDS",
         svc="AmazonRDS", region="ap-south-1", utype="APS3-InstanceUsage:db.r5.large",
         rate=0.25, kind="hourly", acc="prod",
         tags=tags("Payments", "prod", "premium"), anomaly=True),
    dict(rid="arn:aws:rds:ap-south-1:222222222222:db:shared-db", code="AmazonRDS",
         svc="AmazonRDS", region="ap-south-1", utype="APS3-InstanceUsage:db.m5.large",
         rate=0.171, kind="hourly", acc="prod", tags=tags("Platform", "prod", "shared")),
    dict(rid="finops-app-assets", code="AmazonS3", svc="AmazonS3", region="ap-south-1",
         utype="APS3-TimedStorage-ByteHrs", rate=0.025, kind="storage", qty=5000, acc="prod",
         tags=tags("Platform", "prod", "shared")),
    dict(rid="finops-ml-datasets", code="AmazonS3", svc="AmazonS3", region="us-east-1",
         utype="TimedStorage-ByteHrs", rate=0.023, kind="storage", qty=12000, acc="prod",
         tags=tags("ML", "prod", "enterprise")),
    dict(rid="arn:aws:lambda:ap-south-1:222222222222:function:notify", code="AWSLambda",
         svc="AWSLambda", region="ap-south-1", utype="APS3-Lambda-GB-Second",
         rate=0.0000166667, kind="traffic", qty=400_000, acc="prod",
         tags=tags("Payments", "prod", "premium")),
    dict(rid="E2CDNFINOPS01", code="AmazonCloudFront", svc="AmazonCloudFront", region="global",
         utype="IN-DataTransfer-Out-Bytes", rate=0.109, kind="traffic", qty=800, acc="prod",
         tags=tags("Platform", "prod", "shared")),
    dict(rid="arn:aws:dynamodb:ap-south-1:222222222222:table/search-index", code="AmazonDynamoDB",
         svc="AmazonDynamoDB", region="ap-south-1", utype="APS3-WriteRequestUnits",
         rate=0.00000142, kind="traffic", qty=20_000_000, acc="prod", tags=None),   # untagged
    dict(rid="nat-0f6devgateway", code="AmazonEC2", svc="AmazonEC2", region="ap-south-1",
         utype="APS3-NatGateway-Hours", rate=0.056, kind="hourly", acc="dev", tags=None),  # untagged
]


def aws_tags_json(t):
    # CUR 2.0 stores user tags as a map with "user_" prefixed keys
    return "" if t is None else json.dumps({f"user_{k}": v for k, v in t.items()})


def line_id():
    return "".join(rng.choice(list("abcdefghijklmnopqrstuvwxyz234567"), 52))


def generate_aws() -> pd.DataFrame:
    rows = []
    for i, d in enumerate(dates):
        for r in AWS_RESOURCES:
            qty = qty_for(r, i, d)
            rate = r["rate"] * (ANOMALY_FACTOR if r.get("anomaly") and i >= ANOMALY_DAY else 1)
            cost = qty * rate
            covered = r.get("sp", False)
            rows.append({
                "identity_line_item_id": line_id(),
                "bill_payer_account_id": AWS_PAYER,
                "line_item_usage_account_id": AWS_ACC[r["acc"]],
                "line_item_line_item_type": "SavingsPlanCoveredUsage" if covered else "Usage",
                "line_item_usage_start_date": d,
                "line_item_usage_end_date": d + pd.Timedelta(days=1),
                "line_item_product_code": r["code"],
                "product_servicecode": r["svc"],
                "product_region_code": r["region"],
                "line_item_resource_id": r["rid"],
                "line_item_usage_type": r["utype"],
                "line_item_usage_amount": round(qty, 6),
                "line_item_unblended_rate": round(rate, 10),
                "line_item_unblended_cost": round(cost, 6),
                "pricing_public_on_demand_cost": round(cost, 6),
                "savings_plan_savings_plan_effective_cost": round(cost * SP_DISCOUNT, 6) if covered else 0.0,
                "reservation_effective_cost": 0.0,
                "line_item_currency_code": "USD",
                "resource_tags": aws_tags_json(r["tags"]),
            })
    df = pd.DataFrame(rows)

    # monthly Tax lines per usage account + monthly Credit on prod
    df["_month"] = df["line_item_usage_start_date"].dt.to_period("M")
    extra = []
    for (acc, month), g in df.groupby(["line_item_usage_account_id", "_month"]):
        start = month.start_time
        end = (month + 1).start_time
        base = {
            "bill_payer_account_id": AWS_PAYER, "line_item_usage_account_id": acc,
            "line_item_usage_start_date": start, "line_item_usage_end_date": end,
            "product_region_code": "", "line_item_resource_id": "",
            "line_item_usage_amount": 0.0, "line_item_unblended_rate": 0.0,
            "pricing_public_on_demand_cost": 0.0,
            "savings_plan_savings_plan_effective_cost": 0.0, "reservation_effective_cost": 0.0,
            "line_item_currency_code": "USD", "resource_tags": "",
        }
        tax = g["line_item_unblended_cost"].sum() * GST_RATE
        extra.append({**base, "identity_line_item_id": line_id(), "line_item_line_item_type": "Tax",
                      "line_item_product_code": "AWS", "product_servicecode": "Tax",
                      "line_item_usage_type": "Tax:GST", "line_item_unblended_cost": round(tax, 6)})
        if acc == AWS_ACC["prod"]:
            extra.append({**base, "identity_line_item_id": line_id(), "line_item_line_item_type": "Credit",
                          "line_item_product_code": "AWS", "product_servicecode": "Credit",
                          "line_item_usage_type": "PromotionalCredit",
                          "line_item_unblended_cost": MONTHLY_CREDIT})
    df = pd.concat([df.drop(columns="_month"), pd.DataFrame(extra)], ignore_index=True)
    return df.sort_values(["line_item_usage_start_date", "line_item_usage_account_id"]).reset_index(drop=True)


# ---------------- Azure ----------------
AZ_BILLING_ACCOUNT = "86115370"
AZ_SUB = {"prod": "a1b2c3d4-0000-4000-8000-000000000001",
          "dev": "a1b2c3d4-0000-4000-8000-000000000002"}


def az_rid(sub, rg, provider, name):
    return f"/subscriptions/{AZ_SUB[sub]}/resourceGroups/{rg}/providers/{provider}/{name}"


AZ_RESOURCES = [
    dict(rid=az_rid("prod", "rg-payments", "Microsoft.Compute/virtualMachines", "payments-worker"),
         cat="Virtual Machines", sub_cat="Dsv5 Series", meter="D4s v5", unit="1 Hour",
         loc="centralindia", rate=0.192, kind="hourly", sub="prod",
         tags=tags("Payments", "prod", "premium"), reserved=True),
    dict(rid=az_rid("prod", "rg-search", "Microsoft.Compute/virtualMachines", "search-indexer"),
         cat="Virtual Machines", sub_cat="Dsv5 Series", meter="D8s v5", unit="1 Hour",
         loc="centralindia", rate=0.384, kind="hourly", sub="prod", tags=tags("Search", "prod", "free")),
    dict(rid=az_rid("prod", "rg-ml", "Microsoft.Compute/virtualMachines", "ml-gpu-01"),
         cat="Virtual Machines", sub_cat="NCSv3 Series", meter="NC6s v3", unit="1 Hour",
         loc="eastus", rate=3.06, kind="variable", range=(2, 8), sub="prod",
         tags=tags("ML", "prod", "enterprise")),
    dict(rid=az_rid("dev", "rg-dev", "Microsoft.Compute/virtualMachines", "dev-box"),
         cat="Virtual Machines", sub_cat="BS Series", meter="B2s", unit="1 Hour",
         loc="centralindia", rate=0.0416, kind="hourly", sub="dev", tags=None),        # untagged
    dict(rid=az_rid("prod", "rg-platform", "Microsoft.Sql/servers", "sql-shared/databases/shared-db"),
         cat="SQL Database", sub_cat="General Purpose - Compute Gen5", meter="vCore", unit="1 Hour",
         loc="centralindia", rate=0.5, kind="hourly", sub="prod", tags=tags("Platform", "prod", "shared")),
    dict(rid=az_rid("prod", "rg-payments", "Microsoft.Sql/servers", "sql-pay/databases/payments-db"),
         cat="SQL Database", sub_cat="General Purpose - Compute Gen5", meter="vCore", unit="1 Hour",
         loc="centralindia", rate=0.25, kind="hourly", sub="prod", tags=tags("Payments", "prod", "premium")),
    dict(rid=az_rid("prod", "rg-platform", "Microsoft.Storage/storageAccounts", "stfinopsassets"),
         cat="Storage", sub_cat="Hot Block Blob", meter="Hot LRS Data Stored", unit="1 GB/Month",
         loc="centralindia", rate=0.0184, kind="storage", qty=8000, sub="prod",
         tags=tags("Platform", "prod", "shared")),
    dict(rid=az_rid("prod", "rg-ml", "Microsoft.Storage/storageAccounts", "stmlarchive"),
         cat="Storage", sub_cat="Archive Block Blob", meter="Archive LRS Data Stored", unit="1 GB/Month",
         loc="eastus", rate=0.002, kind="storage", qty=20000, sub="prod",
         tags=tags("ML", "prod", "enterprise")),
    dict(rid=az_rid("prod", "rg-platform", "Microsoft.Web/serverFarms", "asp-frontend"),
         cat="Azure App Service", sub_cat="Premium v3 Plan", meter="P1 v3 App", unit="1 Hour",
         loc="centralindia", rate=0.2, kind="hourly", sub="prod", tags=tags("Platform", "prod", "shared")),
]


def generate_azure() -> pd.DataFrame:
    rows = []
    for i, d in enumerate(dates):
        for r in AZ_RESOURCES:
            qty = qty_for(r, i, d)
            reserved = r.get("reserved", False)
            eff_price = r["rate"] * (AZ_RESERVATION_DISCOUNT if reserved else 1)
            rows.append({
                "BillingAccountId": AZ_BILLING_ACCOUNT,
                "SubscriptionId": AZ_SUB[r["sub"]],
                "Date": d,
                "ChargeType": "Usage",
                "PricingModel": "Reservation" if reserved else "OnDemand",
                "MeterCategory": r["cat"],
                "MeterSubCategory": r["sub_cat"],
                "MeterName": r["meter"],
                "UnitOfMeasure": r["unit"],
                "ResourceId": r["rid"],
                "ResourceLocation": r["loc"],
                "Quantity": round(qty, 6),
                "PayGPrice": r["rate"],
                "EffectivePrice": round(eff_price, 6),
                "CostInBillingCurrency": round(qty * eff_price, 6),
                "BillingCurrency": "USD",
                "Tags": "" if r["tags"] is None else json.dumps(r["tags"]),
            })
    return pd.DataFrame(rows)


# ---------------- Telemetry (DAU) ----------------
TIERS = {"free": (12000, 40), "premium": (2500, 180), "enterprise": (300, 900)}  # (base DAU, API calls/user)


def generate_dau() -> pd.DataFrame:
    rows = []
    for i, d in enumerate(dates):
        for tier, (base, calls) in TIERS.items():
            dau = int(base * traffic(i, d) * rng.normal(1, 0.02))
            rows.append({"date": d, "tier": tier, "daily_active_users": dau,
                         "api_calls": int(dau * calls * rng.normal(1, 0.05))})
    return pd.DataFrame(rows)


def save(df: pd.DataFrame, folder: str, name: str):
    path = OUT / folder
    path.mkdir(parents=True, exist_ok=True)
    df.to_csv(path / f"{name}.csv", index=False)
    df.to_parquet(path / f"{name}.parquet", index=False)
    print(f"{folder}/{name}: {len(df):,} rows")


if __name__ == "__main__":
    aws, azure, dau = generate_aws(), generate_azure(), generate_dau()
    save(aws, "aws", "aws_cur_sample")
    save(azure, "azure", "azure_cost_sample")
    save(dau, "telemetry", "daily_active_users")
    print(f"Billing rows total: {len(aws) + len(azure):,} | anomaly starts {ANOMALY_DATE.date()}")
