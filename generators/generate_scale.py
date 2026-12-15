"""
FinOpsFlow - scale-up data generator (default ~10 million billing rows).

Same schemas as generate_sample.py, but:
  * a fleet of thousands of resources instead of a handful,
  * AWS rows are HOURLY (like a real CUR), Azure rows are DAILY (like a real export),
  * generated one day at a time with numpy (vectorized) and written as one Parquet file
    per day, so memory stays small no matter how many rows you ask for.

Output (partitioned by day):
    data/scale/raw/aws/date=2026-09-01/part.parquet ...   + aws/adjustments/part.parquet
    data/scale/raw/azure/date=2026-09-01/part.parquet ...
    data/scale/raw/telemetry/daily_active_users.parquet

Planted story (same as the small dataset): from the anomaly day, Payments prod EC2/RDS
resources cost 40% more while user counts stay flat.

Run from repo root:
    python generators/generate_scale.py
    python generators/generate_scale.py --target-rows 2000000     # smaller, quicker
"""
import argparse
import json
import math
import shutil
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]

START = pd.Timestamp("2026-09-01")
AWS_SHARE = 0.92                 # AWS is hourly (many rows per resource), Azure daily -> row split != cost split
ANOMALY_FACTOR = 1.40
SP_DISCOUNT = 0.72
AZ_RESERVATION_DISCOUNT = 0.60
GST_RATE = 0.18
MONTHLY_CREDIT = -50.0
UNTAGGED_SHARE = 0.13
N_AWS_ACCOUNTS = 12
N_AZ_SUBS = 6
AWS_PAYER = "111111111111"

TEAMS = ["Payments", "Search", "ML", "Platform"]
TEAM_P = [0.25, 0.25, 0.15, 0.35]
TEAM_TIER = {"Payments": "premium", "Search": "free", "ML": "enterprise", "Platform": "shared"}
ENVS = ["prod", "staging", "dev"]
ENV_P = [0.70, 0.15, 0.15]

# kind: 0 = always-on hourly, 1 = traffic driven, 2 = storage
AWS_SERVICES = {
    "ec2": dict(code="AmazonEC2", kind=0, weight=0.52, types=[
        ("BoxUsage:t3.medium", 0.0416), ("BoxUsage:m5.large", 0.096), ("BoxUsage:m5.xlarge", 0.192),
        ("BoxUsage:c5.2xlarge", 0.34), ("BoxUsage:r5.large", 0.126)]),
    "rds": dict(code="AmazonRDS", kind=0, weight=0.10, types=[
        ("InstanceUsage:db.m5.large", 0.171), ("InstanceUsage:db.r5.large", 0.25),
        ("InstanceUsage:db.r5.xlarge", 0.50)]),
    "s3": dict(code="AmazonS3", kind=2, weight=0.12, base=(500, 20000),
               types=[("TimedStorage-ByteHrs", 0.025)]),                      # base = GB stored
    "lambda": dict(code="AWSLambda", kind=1, weight=0.12, base=(2000, 40000),
                   types=[("Lambda-GB-Second", 0.0000166667)]),               # base = GB-seconds / hour
    "dynamodb": dict(code="AmazonDynamoDB", kind=1, weight=0.09, base=(50_000, 1_500_000),
                     types=[("WriteRequestUnits", 0.00000142)]),              # base = write units / hour
    "cloudfront": dict(code="AmazonCloudFront", kind=1, weight=0.05, base=(5, 60),
                       types=[("DataTransfer-Out-Bytes", 0.109)]),            # base = GB / hour
}
AWS_REGIONS = [("ap-south-1", "APS3-"), ("us-east-1", ""), ("eu-west-1", "EU-")]
AWS_REGION_P = [0.70, 0.20, 0.10]

AZ_SERVICES = {
    "vm": dict(cat="Virtual Machines", unit="1 Hour", kind=0, weight=0.55, types=[
        ("D2s v5", 0.096), ("D4s v5", 0.192), ("D8s v5", 0.384), ("B2s", 0.0416), ("E4s v5", 0.252)]),
    "sql": dict(cat="SQL Database", unit="1 Hour", kind=0, weight=0.15, types=[
        ("vCore", 0.25), ("vCore 2", 0.50), ("vCore 4", 1.0)]),
    "storage": dict(cat="Storage", unit="1 GB/Month", kind=2, weight=0.15, base=(500, 20000),
                    types=[("Hot LRS Data Stored", 0.0184)]),
    "app": dict(cat="Azure App Service", unit="1 Hour", kind=0, weight=0.15, types=[
        ("P1 v3 App", 0.20), ("P2 v3 App", 0.40)]),
}
AZ_LOCATIONS = ["centralindia", "eastus", "westeurope"]
AZ_LOCATION_P = [0.70, 0.20, 0.10]

STR, F64, TS = pa.string(), pa.float64(), pa.timestamp("us")
AWS_SCHEMA = pa.schema([
    ("identity_line_item_id", STR), ("bill_payer_account_id", STR),
    ("line_item_usage_account_id", STR), ("line_item_line_item_type", STR),
    ("line_item_usage_start_date", TS), ("line_item_usage_end_date", TS),
    ("line_item_product_code", STR), ("product_servicecode", STR), ("product_region_code", STR),
    ("line_item_resource_id", STR), ("line_item_usage_type", STR),
    ("line_item_usage_amount", F64), ("line_item_unblended_rate", F64),
    ("line_item_unblended_cost", F64), ("pricing_public_on_demand_cost", F64),
    ("savings_plan_savings_plan_effective_cost", F64), ("reservation_effective_cost", F64),
    ("line_item_currency_code", STR), ("resource_tags", STR),
])
AZ_SCHEMA = pa.schema([
    ("BillingAccountId", STR), ("SubscriptionId", STR), ("Date", TS), ("ChargeType", STR),
    ("PricingModel", STR), ("MeterCategory", STR), ("MeterSubCategory", STR), ("MeterName", STR),
    ("UnitOfMeasure", STR), ("ResourceId", STR), ("ResourceLocation", STR), ("Quantity", F64),
    ("PayGPrice", F64), ("EffectivePrice", F64), ("CostInBillingCurrency", F64),
    ("BillingCurrency", STR), ("Tags", STR),
])


def traffic(day_idx: int, weekday: int) -> float:
    return (1 + 0.002 * day_idx) * (0.8 if weekday >= 5 else 1.0)


def pick(rng, n, probs):
    return rng.choice(len(probs), n, p=np.asarray(probs) / np.sum(probs))


def us(ts: pd.Timestamp) -> np.datetime64:
    return ts.to_datetime64().astype("datetime64[us]")


# ---------------------------------------------------------------- catalogs
def build_aws_catalog(n: int, rng) -> dict:
    names = list(AWS_SERVICES)
    svc = pick(rng, n, [AWS_SERVICES[k]["weight"] for k in names])
    team = pick(rng, n, TEAM_P)
    env = pick(rng, n, ENV_P)
    acc = rng.integers(0, N_AWS_ACCOUNTS, n)
    reg = pick(rng, n, AWS_REGION_P)
    untagged = rng.random(n) < UNTAGGED_SHARE
    sp_roll, type_roll, base_roll = rng.random(n), rng.random(n), rng.random(n)

    cols = {k: [] for k in ["acc_id", "code", "region", "rid", "utype", "tags"]}
    rate, base, kind = np.zeros(n), np.zeros(n), np.zeros(n, dtype=np.int8)
    sp, anomaly = np.zeros(n, dtype=bool), np.zeros(n, dtype=bool)
    for i in range(n):
        name = names[svc[i]]
        s = AWS_SERVICES[name]
        utype, r = s["types"][int(type_roll[i] * len(s["types"]))]
        region, prefix = AWS_REGIONS[reg[i]]
        if name == "cloudfront":
            region, prefix = "global", "IN-"
        acc_id = str(200_000_000_000 + int(acc[i]))
        rid = {"ec2": f"i-{i:012x}",
               "rds": f"arn:aws:rds:{region}:{acc_id}:db:db-{i:06d}",
               "s3": f"finops-bucket-{i:06d}",
               "lambda": f"arn:aws:lambda:{region}:{acc_id}:function:fn-{i:06d}",
               "dynamodb": f"arn:aws:dynamodb:{region}:{acc_id}:table/tbl-{i:06d}",
               "cloudfront": f"E{i:012X}"}[name]
        t, e = TEAMS[team[i]], ENVS[env[i]]
        cols["acc_id"].append(acc_id)
        cols["code"].append(s["code"])
        cols["region"].append(region)
        cols["rid"].append(rid)
        cols["utype"].append(prefix + utype)
        cols["tags"].append("" if untagged[i] else json.dumps(
            {"user_team": t, "user_env": e, "user_tier": TEAM_TIER[t]}))
        rate[i] = r
        kind[i] = s["kind"]
        if "base" in s:
            lo, hi = s["base"]
            base[i] = lo + base_roll[i] * (hi - lo)
        sp[i] = name == "ec2" and e == "prod" and sp_roll[i] < 0.6
        anomaly[i] = t == "Payments" and e == "prod" and name in ("ec2", "rds")
    return {"n": n, "rate": rate, "base": base, "kind": kind, "sp": sp, "anomaly": anomaly,
            "acc_idx": acc.astype(np.int64),
            **{k: pa.array(v, STR) for k, v in cols.items()}}


def build_az_catalog(n: int, rng) -> dict:
    names = list(AZ_SERVICES)
    svc = pick(rng, n, [AZ_SERVICES[k]["weight"] for k in names])
    team = pick(rng, n, TEAM_P)
    env = pick(rng, n, ENV_P)
    sub = rng.integers(0, N_AZ_SUBS, n)
    loc = pick(rng, n, AZ_LOCATION_P)
    untagged = rng.random(n) < UNTAGGED_SHARE
    res_roll, type_roll, base_roll = rng.random(n), rng.random(n), rng.random(n)

    cols = {k: [] for k in ["sub_id", "cat", "meter", "unit", "rid", "loc", "pricing", "tags"]}
    rate, base, kind = np.zeros(n), np.zeros(n), np.zeros(n, dtype=np.int8)
    reserved = np.zeros(n, dtype=bool)
    for i in range(n):
        name = names[svc[i]]
        s = AZ_SERVICES[name]
        meter, r = s["types"][int(type_roll[i] * len(s["types"]))]
        sub_id = f"a1b2c3d4-0000-4000-8000-{int(sub[i]) + 1:012d}"
        t, e = TEAMS[team[i]], ENVS[env[i]]
        provider = {"vm": "Microsoft.Compute/virtualMachines/vm", "sql": "Microsoft.Sql/servers/sql",
                    "storage": "Microsoft.Storage/storageAccounts/st",
                    "app": "Microsoft.Web/serverFarms/asp"}[name]
        is_res = name == "vm" and e == "prod" and res_roll[i] < 0.4
        cols["sub_id"].append(sub_id)
        cols["cat"].append(s["cat"])
        cols["meter"].append(meter)
        cols["unit"].append(s["unit"])
        cols["rid"].append(f"/subscriptions/{sub_id}/resourceGroups/rg-{t.lower()}/providers/{provider}-{i:06d}")
        cols["loc"].append(AZ_LOCATIONS[loc[i]])
        cols["pricing"].append("Reservation" if is_res else "OnDemand")
        cols["tags"].append("" if untagged[i] else json.dumps(
            {"team": t, "env": e, "tier": TEAM_TIER[t]}))
        rate[i] = r
        kind[i] = s["kind"]
        reserved[i] = is_res
        if "base" in s:
            lo, hi = s["base"]
            base[i] = lo + base_roll[i] * (hi - lo)
    return {"n": n, "rate": rate, "base": base, "kind": kind, "reserved": reserved,
            **{k: pa.array(v, STR) for k, v in cols.items()}}


# ---------------------------------------------------------------- one day of rows
def aws_day(cat, d, day_idx, anomaly_day, rng):
    n = cat["n"]
    ridx = np.tile(np.arange(n), 24)                 # resource index for each row
    hour = np.repeat(np.arange(24), n)               # hour of day for each row
    m = len(ridx)
    diurnal = 0.75 + 0.25 * np.sin((hour - 6) / 24 * 2 * np.pi)
    kind, base = cat["kind"][ridx], cat["base"][ridx]
    noise = rng.normal(1, 0.04, m)
    qty = np.where(kind == 0, 1.0,
                   np.where(kind == 1, base * traffic(day_idx, d.dayofweek) * diurnal * noise,
                            base * (1 + 0.003 * day_idx) / 730))
    spike = cat["anomaly"][ridx] & (day_idx >= anomaly_day)
    rate = cat["rate"][ridx] * np.where(spike, ANOMALY_FACTOR, 1.0)
    cost = qty * rate
    sp = cat["sp"][ridx]

    start = us(d) + (hour * 3_600_000_000).astype("timedelta64[us]")
    end = start + np.timedelta64(1, "h")
    take = pa.array(ridx)
    ids = pc.binary_join_element_wise(
        pa.repeat(f"{d:%Y%m%d}", m), pc.cast(pa.array(np.arange(m)), STR), "-")

    table = pa.table({
        "identity_line_item_id": ids,
        "bill_payer_account_id": pa.repeat(AWS_PAYER, m),
        "line_item_usage_account_id": pc.take(cat["acc_id"], take),
        "line_item_line_item_type": pc.if_else(pa.array(sp), "SavingsPlanCoveredUsage", "Usage"),
        "line_item_usage_start_date": pa.array(start, TS),
        "line_item_usage_end_date": pa.array(end, TS),
        "line_item_product_code": pc.take(cat["code"], take),
        "product_servicecode": pc.take(cat["code"], take),
        "product_region_code": pc.take(cat["region"], take),
        "line_item_resource_id": pc.take(cat["rid"], take),
        "line_item_usage_type": pc.take(cat["utype"], take),
        "line_item_usage_amount": np.round(qty, 6),
        "line_item_unblended_rate": np.round(rate, 10),
        "line_item_unblended_cost": np.round(cost, 6),
        "pricing_public_on_demand_cost": np.round(cost, 6),
        "savings_plan_savings_plan_effective_cost": np.round(np.where(sp, cost * SP_DISCOUNT, 0.0), 6),
        "reservation_effective_cost": np.zeros(m),
        "line_item_currency_code": pa.repeat("USD", m),
        "resource_tags": pc.take(cat["tags"], take),
    }, schema=AWS_SCHEMA)
    per_account_cost = np.bincount(cat["acc_idx"][ridx], weights=cost, minlength=N_AWS_ACCOUNTS)
    return table, per_account_cost


def az_day(cat, d, day_idx, rng):
    n = cat["n"]
    idx = np.arange(n)
    kind, base = cat["kind"], cat["base"]
    qty = np.where(kind == 0, 24.0, base * (1 + 0.003 * day_idx) / 30)
    eff_price = cat["rate"] * np.where(cat["reserved"], AZ_RESERVATION_DISCOUNT, 1.0)
    take = pa.array(idx)
    return pa.table({
        "BillingAccountId": pa.repeat("86115370", n),
        "SubscriptionId": cat["sub_id"],
        "Date": pa.array(np.full(n, us(d)), TS),
        "ChargeType": pa.repeat("Usage", n),
        "PricingModel": cat["pricing"],
        "MeterCategory": cat["cat"],
        "MeterSubCategory": cat["cat"],
        "MeterName": cat["meter"],
        "UnitOfMeasure": cat["unit"],
        "ResourceId": cat["rid"],
        "ResourceLocation": cat["loc"],
        "Quantity": np.round(qty, 6),
        "PayGPrice": cat["rate"],
        "EffectivePrice": np.round(eff_price, 6),
        "CostInBillingCurrency": np.round(qty * eff_price, 6),
        "BillingCurrency": pa.repeat("USD", n),
        "Tags": cat["tags"],
    }, schema=AZ_SCHEMA)


def aws_adjustments(monthly_cost: dict) -> pa.Table:
    """Monthly Tax line per usage account + monthly Credit on the first account."""
    rows = {name: [] for name in AWS_SCHEMA.names}
    k = 0
    for month, per_acc in sorted(monthly_cost.items()):
        start = month.to_timestamp()
        end = (month + 1).to_timestamp()
        for a in range(N_AWS_ACCOUNTS):
            acc_id = str(200_000_000_000 + a)
            for kind, svc, utype, cost in [("Tax", "Tax", "Tax:GST", round(per_acc[a] * GST_RATE, 6)),
                                           ("Credit", "Credit", "PromotionalCredit", MONTHLY_CREDIT)]:
                if kind == "Credit" and a != 0:
                    continue
                k += 1
                rows["identity_line_item_id"].append(f"adj-{k:06d}")
                rows["bill_payer_account_id"].append(AWS_PAYER)
                rows["line_item_usage_account_id"].append(acc_id)
                rows["line_item_line_item_type"].append(kind)
                rows["line_item_usage_start_date"].append(start.to_pydatetime())
                rows["line_item_usage_end_date"].append(end.to_pydatetime())
                rows["line_item_product_code"].append("AWS")
                rows["product_servicecode"].append(svc)
                rows["product_region_code"].append("")
                rows["line_item_resource_id"].append("")
                rows["line_item_usage_type"].append(utype)
                rows["line_item_usage_amount"].append(0.0)
                rows["line_item_unblended_rate"].append(0.0)
                rows["line_item_unblended_cost"].append(cost)
                rows["pricing_public_on_demand_cost"].append(0.0)
                rows["savings_plan_savings_plan_effective_cost"].append(0.0)
                rows["reservation_effective_cost"].append(0.0)
                rows["line_item_currency_code"].append("USD")
                rows["resource_tags"].append("")
    return pa.table(rows, schema=AWS_SCHEMA)


def telemetry(dates, rng) -> pa.Table:
    tiers = {"free": (12000, 40), "premium": (2500, 180), "enterprise": (300, 900)}
    out = {"date": [], "tier": [], "daily_active_users": [], "api_calls": []}
    for i, d in enumerate(dates):
        for tier, (base, calls) in tiers.items():
            dau = int(base * traffic(i, d.dayofweek) * rng.normal(1, 0.02))
            out["date"].append(d.to_pydatetime())
            out["tier"].append(tier)
            out["daily_active_users"].append(dau)
            out["api_calls"].append(int(dau * calls * rng.normal(1, 0.05)))
    return pa.table(out)


# ---------------------------------------------------------------- driver
def generate(target_rows: int = 10_000_000, days: int = 90, out: Path = ROOT / "data" / "scale" / "raw",
             seed: int = 42, verbose: bool = True) -> dict:
    t0 = time.time()
    out = Path(out)
    for sub in ("aws", "azure", "telemetry"):          # this script owns these folders
        shutil.rmtree(out / sub, ignore_errors=True)
    rng = np.random.default_rng(seed)
    dates = pd.date_range(START, periods=days, freq="D")
    anomaly_day = min(60, int(days * 2 / 3))

    n_aws = max(1, math.ceil(target_rows * AWS_SHARE / (days * 24)))
    n_az = max(1, math.ceil(target_rows * (1 - AWS_SHARE) / days))
    aws_cat, az_cat = build_aws_catalog(n_aws, rng), build_az_catalog(n_az, rng)
    if verbose:
        print(f"Fleet: {n_aws:,} AWS resources (hourly) + {n_az:,} Azure resources (daily), {days} days")

    monthly = {}
    rows = {"aws": 0, "azure": 0}
    for i, d in enumerate(dates):
        t_aws, acc_cost = aws_day(aws_cat, d, i, anomaly_day, rng)
        monthly.setdefault(d.to_period("M"), np.zeros(N_AWS_ACCOUNTS))
        monthly[d.to_period("M")] += acc_cost
        for provider, table in (("aws", t_aws), ("azure", az_day(az_cat, d, i, rng))):
            path = out / provider / f"date={d:%Y-%m-%d}" / "part.parquet"
            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(table, path, compression="snappy")
            rows[provider] += table.num_rows
        if verbose and (i + 1) % 10 == 0:
            print(f"  day {i + 1}/{days}  ({time.time() - t0:.0f}s)")

    adj = aws_adjustments(monthly)
    (out / "aws" / "adjustments").mkdir(parents=True, exist_ok=True)
    pq.write_table(adj, out / "aws" / "adjustments" / "part.parquet", compression="snappy")
    rows["aws"] += adj.num_rows
    (out / "telemetry").mkdir(parents=True, exist_ok=True)
    pq.write_table(telemetry(dates, rng), out / "telemetry" / "daily_active_users.parquet")

    size_mb = sum(f.stat().st_size for f in out.rglob("*.parquet")) / 1e6
    stats = {**rows, "total": rows["aws"] + rows["azure"], "seconds": time.time() - t0, "size_mb": size_mb,
             "anomaly_date": str(dates[anomaly_day].date())}
    if verbose:
        print(f"Done: {stats['total']:,} billing rows ({rows['aws']:,} AWS + {rows['azure']:,} Azure), "
              f"{size_mb:,.0f} MB Parquet, {stats['seconds']:.0f}s, anomaly starts {stats['anomaly_date']}")
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Generate a large synthetic AWS + Azure billing dataset")
    ap.add_argument("--target-rows", type=int, default=10_000_000)
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--out", default=str(ROOT / "data" / "scale" / "raw"))
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    generate(a.target_rows, a.days, Path(a.out), a.seed)
