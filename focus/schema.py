"""Target FOCUS 1.0 schema (core subset) shared by all mappers and the validator."""
import pyarrow as pa

TS = pa.timestamp("us")

FOCUS_SCHEMA = pa.schema([
    ("ProviderName", pa.string()),
    ("PublisherName", pa.string()),
    ("InvoiceIssuerName", pa.string()),
    ("BillingAccountId", pa.string()),
    ("SubAccountId", pa.string()),
    ("BillingPeriodStart", TS),
    ("BillingPeriodEnd", TS),
    ("ChargePeriodStart", TS),
    ("ChargePeriodEnd", TS),
    ("ChargeCategory", pa.string()),
    ("PricingCategory", pa.string()),
    ("ServiceName", pa.string()),
    ("ServiceCategory", pa.string()),
    ("ResourceId", pa.string()),
    ("RegionId", pa.string()),
    ("ConsumedQuantity", pa.float64()),
    ("ConsumedUnit", pa.string()),
    ("ListUnitPrice", pa.float64()),
    ("ListCost", pa.float64()),
    ("BilledCost", pa.float64()),
    ("EffectiveCost", pa.float64()),
    ("BillingCurrency", pa.string()),
    ("Tags", pa.string()),   # flat JSON object: {"team": ..., "env": ..., "tier": ...}
])

ALLOWED_CHARGE_CATEGORY = {"Usage", "Purchase", "Tax", "Credit", "Adjustment"}
ALLOWED_PRICING_CATEGORY = {"Standard", "Dynamic", "Committed", "Other"}
import csv as _csv
from pathlib import Path as _Path

with open(_Path(__file__).with_name("service_category.csv"), newline="") as _f:
    ALLOWED_SERVICE_CATEGORY = frozenset(
        {r["service_category"] for r in _csv.DictReader(_f)} | {"Tax", "Credit"}
    )