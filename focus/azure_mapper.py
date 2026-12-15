"""
Azure cost export -> FOCUS 1.0 normalizer (PyArrow, fully vectorized).

Implements the Azure column of docs/focus_mapping.md.

Usage (from repo root):
    python -m focus.azure_mapper
    python -m focus.azure_mapper --input data/raw/azure --output data/focus/azure_focus.parquet
"""
import argparse
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from focus.common import (
    ROOT, billing_period, empty_to_null, load_service_lookup, map_column, normalize_tags, read_raw,
)
from focus.schema import FOCUS_SCHEMA

# --- rule tables (docs/focus_mapping.md sections 3.1, 3.2, 3.5) ---
CHARGE_CATEGORY_MAP = {"Usage": "Usage"}
PRICING_CATEGORY_MAP = {"OnDemand": "Standard", "Reservation": "Committed"}
UNIT_MAP = {"1 Hour": "Hours", "1 GB/Month": "GB-Months"}

ONE_DAY = pa.scalar(86400 * 1_000_000, pa.duration("us"))

REQUIRED_RAW_COLUMNS = [
    "BillingAccountId", "SubscriptionId", "Date", "ChargeType", "PricingModel",
    "MeterCategory", "UnitOfMeasure", "ResourceId", "ResourceLocation", "Quantity",
    "PayGPrice", "CostInBillingCurrency", "BillingCurrency", "Tags",
]


def normalize_azure(raw: pa.Table) -> pa.Table:
    missing = [c for c in REQUIRED_RAW_COLUMNS if c not in raw.column_names]
    if missing:
        raise ValueError(f"Raw Azure table is missing columns: {missing}")

    n = raw.num_rows
    c = {name: raw[name].combine_chunks() for name in raw.column_names}

    # 3.1 / 3.2 categories
    charge_cat = map_column(c["ChargeType"], CHARGE_CATEGORY_MAP, "ChargeType")
    pricing_cat = map_column(c["PricingModel"], PRICING_CATEGORY_MAP, "PricingModel")

    # 3.4 service name / category
    lookup = load_service_lookup("Azure")
    meter_cat = c["MeterCategory"]
    service_name = map_column(meter_cat, {k: v[0] for k, v in lookup.items()}, "MeterCategory")
    service_cat = map_column(meter_cat, {k: v[1] for k, v in lookup.items()}, "MeterCategory")

    # 3.5 consumed unit
    unit = map_column(c["UnitOfMeasure"], UNIT_MAP, "UnitOfMeasure")

    # costs: ListCost = PAYG price x quantity; Billed = Effective = CostInBillingCurrency
    qty = c["Quantity"].cast(pa.float64())
    payg = c["PayGPrice"].cast(pa.float64())
    cost = c["CostInBillingCurrency"].cast(pa.float64())

    # time columns: Azure rows are daily
    charge_start = c["Date"].cast(pa.timestamp("us"))
    charge_end = pc.add(charge_start, ONE_DAY)
    period_start, period_end = billing_period(charge_start)

    out = pa.table({
        "ProviderName": pa.repeat("Microsoft", n),
        "PublisherName": pa.repeat("Microsoft", n),
        "InvoiceIssuerName": pa.repeat("Microsoft", n),
        "BillingAccountId": c["BillingAccountId"],
        "SubAccountId": c["SubscriptionId"],
        "BillingPeriodStart": period_start,
        "BillingPeriodEnd": period_end,
        "ChargePeriodStart": charge_start,
        "ChargePeriodEnd": charge_end,
        "ChargeCategory": charge_cat,
        "PricingCategory": pricing_cat,
        "ServiceName": service_name,
        "ServiceCategory": service_cat,
        "ResourceId": empty_to_null(c["ResourceId"]),
        "RegionId": empty_to_null(c["ResourceLocation"]),
        "ConsumedQuantity": qty,
        "ConsumedUnit": unit,
        "ListUnitPrice": payg,
        "ListCost": pc.multiply(payg, qty),
        "BilledCost": cost,
        "EffectiveCost": cost,
        "BillingCurrency": c["BillingCurrency"],
        "Tags": normalize_tags(c["Tags"]),
    })
    return out.cast(FOCUS_SCHEMA)


def reconcile(raw: pa.Table, out: pa.Table, tol: float = 0.01, verbose: bool = True) -> float:
    """Independent check (pandas) of row count and total cost."""
    expected = raw.select(["CostInBillingCurrency"]).to_pandas()["CostInBillingCurrency"].sum()
    actual = pc.sum(out["BilledCost"]).as_py()
    assert raw.num_rows == out.num_rows, f"Row count mismatch: {raw.num_rows} vs {out.num_rows}"
    assert abs(expected - actual) <= tol, f"Cost mismatch: expected {expected:.4f}, got {actual:.4f}"
    if verbose:
        print(f"Reconciliation OK: {out.num_rows:,} rows, BilledCost total = {actual:,.2f} USD")
    return actual


def main() -> None:
    p = argparse.ArgumentParser(description="Normalize Azure cost sample data to FOCUS 1.0")
    p.add_argument("--input", default=str(ROOT / "data" / "raw" / "azure"))
    p.add_argument("--output", default=str(ROOT / "data" / "focus" / "azure_focus.parquet"))
    args = p.parse_args()

    raw = read_raw(Path(args.input))
    out = normalize_azure(raw)
    reconcile(raw, out)

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(out, args.output)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
