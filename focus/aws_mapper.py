"""
AWS CUR 2.0 -> FOCUS 1.0 normalizer (PyArrow, fully vectorized).

Implements the rules in docs/focus_mapping.md.

Usage (from repo root):
    python -m focus.aws_mapper
    python -m focus.aws_mapper --input data/raw/aws --output data/focus/aws_focus.parquet
"""
import argparse
import csv
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from focus.schema import FOCUS_SCHEMA

ROOT = Path(__file__).resolve().parents[1]
LOOKUP_PATH = ROOT / "focus" / "service_category.csv"

# --- rule tables (docs/focus_mapping.md sections 3.1, 3.2, 3.5) ---
CHARGE_CATEGORY_MAP = {
    "Usage": "Usage",
    "SavingsPlanCoveredUsage": "Usage",
    "Tax": "Tax",
    "Credit": "Credit",
}
PRICING_CATEGORY_MAP = {
    "Usage": "Standard",
    "SavingsPlanCoveredUsage": "Committed",
    "Tax": None,
    "Credit": None,
}
# patterns must be disjoint: a usage type should match exactly one rule
UNIT_RULES = [
    ("BoxUsage", "Hours"),
    ("InstanceUsage", "Hours"),
    ("NatGateway-Hours", "Hours"),
    ("TimedStorage", "GB-Months"),
    ("Lambda-GB-Second", "GB-Seconds"),
    ("DataTransfer", "GB"),
    ("WriteRequestUnits", "Requests"),
]

NULL_STR = pa.scalar(None, pa.string())
NULL_F64 = pa.scalar(None, pa.float64())

REQUIRED_RAW_COLUMNS = [
    "bill_payer_account_id", "line_item_usage_account_id", "line_item_line_item_type",
    "line_item_usage_start_date", "line_item_usage_end_date", "product_servicecode",
    "product_region_code", "line_item_resource_id", "line_item_usage_type",
    "line_item_usage_amount", "line_item_unblended_rate", "line_item_unblended_cost",
    "pricing_public_on_demand_cost", "savings_plan_savings_plan_effective_cost",
    "line_item_currency_code", "resource_tags",
]


# ---------------- helpers ----------------
def map_column(col: pa.Array, mapping: dict, name: str) -> pa.Array:
    """Dictionary lookup. NULL input -> NULL output. Unknown non-null value -> error."""
    keys = pa.array(list(mapping.keys()), pa.string())
    vals = pa.array(list(mapping.values()), pa.string())
    idx = pc.index_in(col, value_set=keys)
    unmapped = pc.and_(pc.is_valid(col), pc.is_null(idx))
    if pc.any(unmapped).as_py():
        bad = pc.unique(pc.filter(col, unmapped)).to_pylist()
        raise ValueError(f"Unmapped values in {name}: {bad}")
    return pc.take(vals, idx)


def empty_to_null(col: pa.Array) -> pa.Array:
    return pc.if_else(pc.equal(col, ""), NULL_STR, col)


def load_service_lookup() -> dict:
    with open(LOOKUP_PATH, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["provider"] == "AWS"]
    return {r["service_code"]: (r["service_name"], r["service_category"]) for r in rows}


def read_raw(input_dir: Path) -> pa.Table:
    files = sorted(Path(input_dir).glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"No .parquet files in {input_dir}")
    return pa.concat_tables([pq.read_table(p) for p in files])


# ---------------- core ----------------
def normalize_aws(raw: pa.Table) -> pa.Table:
    missing = [c for c in REQUIRED_RAW_COLUMNS if c not in raw.column_names]
    if missing:
        raise ValueError(f"Raw AWS table is missing columns: {missing}")

    n = raw.num_rows
    c = {name: raw[name].combine_chunks() for name in raw.column_names}   # single Arrays

    line_type = c["line_item_line_item_type"]
    usage_type = c["line_item_usage_type"]

    # 3.1 / 3.2 categories
    charge_cat = map_column(line_type, CHARGE_CATEGORY_MAP, "line_item_line_item_type")
    pricing_cat = map_column(line_type, PRICING_CATEGORY_MAP, "line_item_line_item_type")
    is_usage = pc.equal(charge_cat, "Usage")
    is_sp = pc.equal(line_type, "SavingsPlanCoveredUsage")

    # 3.4 service name / category (+ NAT gateway override)
    lookup = load_service_lookup()
    code = c["product_servicecode"]
    service_name = map_column(code, {k: v[0] for k, v in lookup.items()}, "product_servicecode")
    service_cat = map_column(code, {k: v[1] for k, v in lookup.items()}, "product_servicecode")
    service_cat = pc.if_else(pc.match_substring(usage_type, "NatGateway"), "Networking", service_cat)

    # 3.5 consumed unit (Usage rows only)
    unit = pa.nulls(n, pa.string())
    for pattern, u in UNIT_RULES:
        unit = pc.if_else(pc.match_substring(usage_type, pattern), u, unit)
    no_unit = pc.and_(is_usage, pc.is_null(unit))
    if pc.any(no_unit).as_py():
        bad = pc.unique(pc.filter(usage_type, no_unit)).to_pylist()
        raise ValueError(f"No ConsumedUnit rule for usage types: {bad}")
    unit = pc.if_else(is_usage, unit, NULL_STR)

    # 3.3 costs
    unblended = c["line_item_unblended_cost"].cast(pa.float64())
    sp_cost = c["savings_plan_savings_plan_effective_cost"].cast(pa.float64())
    billed = pc.if_else(is_sp, sp_cost, unblended)
    effective = pc.if_else(is_sp, sp_cost, unblended)

    # time columns
    charge_start = c["line_item_usage_start_date"].cast(pa.timestamp("us"))
    charge_end = c["line_item_usage_end_date"].cast(pa.timestamp("us"))
    period_start = pc.floor_temporal(charge_start, unit="month")
    # month start + 32 days always lands inside the next month -> floor again = next month start
    period_end = pc.floor_temporal(
        pc.add(period_start, pa.scalar(32 * 86400 * 1_000_000, pa.duration("us"))), unit="month"
    )

    # 3.6 tags: drop CUR "user_" prefix, empty -> {}
    tags = pc.replace_substring(c["resource_tags"], '"user_', '"')
    tags = pc.if_else(pc.or_(pc.is_null(tags), pc.equal(tags, "")), "{}", tags)

    region = c["product_region_code"]
    region = pc.if_else(pc.equal(region, "global"), NULL_STR, empty_to_null(region))

    out = pa.table({
        "ProviderName": pa.repeat("AWS", n),
        "PublisherName": pa.repeat("AWS", n),
        "InvoiceIssuerName": pa.repeat("AWS", n),
        "BillingAccountId": c["bill_payer_account_id"],
        "SubAccountId": c["line_item_usage_account_id"],
        "BillingPeriodStart": period_start,
        "BillingPeriodEnd": period_end,
        "ChargePeriodStart": charge_start,
        "ChargePeriodEnd": charge_end,
        "ChargeCategory": charge_cat,
        "PricingCategory": pricing_cat,
        "ServiceName": service_name,
        "ServiceCategory": service_cat,
        "ResourceId": empty_to_null(c["line_item_resource_id"]),
        "RegionId": region,
        "ConsumedQuantity": pc.if_else(is_usage, c["line_item_usage_amount"].cast(pa.float64()), NULL_F64),
        "ConsumedUnit": unit,
        "ListUnitPrice": pc.if_else(is_usage, c["line_item_unblended_rate"].cast(pa.float64()), NULL_F64),
        "ListCost": c["pricing_public_on_demand_cost"].cast(pa.float64()),
        "BilledCost": billed,
        "EffectiveCost": effective,
        "BillingCurrency": c["line_item_currency_code"],
        "Tags": tags,
    })
    return out.cast(FOCUS_SCHEMA)


# ---------------- reconciliation (validation rules 6 and 7) ----------------
def reconcile(raw: pa.Table, out: pa.Table, tol: float = 0.01) -> None:
    """Independent check: recompute the expected total with a different code path."""
    df = raw.select(["line_item_line_item_type", "line_item_unblended_cost",
                     "savings_plan_savings_plan_effective_cost"]).to_pandas()
    sp = df["line_item_line_item_type"] == "SavingsPlanCoveredUsage"
    expected = df.loc[~sp, "line_item_unblended_cost"].sum() + \
        df.loc[sp, "savings_plan_savings_plan_effective_cost"].sum()
    actual = pc.sum(out["BilledCost"]).as_py()

    assert raw.num_rows == out.num_rows, f"Row count mismatch: {raw.num_rows} vs {out.num_rows}"
    assert abs(expected - actual) <= tol, f"Cost mismatch: expected {expected:.4f}, got {actual:.4f}"
    print(f"Reconciliation OK: {out.num_rows:,} rows, BilledCost total = {actual:,.2f} USD")


def main() -> None:
    p = argparse.ArgumentParser(description="Normalize AWS CUR sample data to FOCUS 1.0")
    p.add_argument("--input", default=str(ROOT / "data" / "raw" / "aws"))
    p.add_argument("--output", default=str(ROOT / "data" / "focus" / "aws_focus.parquet"))
    args = p.parse_args()

    raw = read_raw(Path(args.input))
    out = normalize_aws(raw)
    reconcile(raw, out)

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(out, args.output)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
