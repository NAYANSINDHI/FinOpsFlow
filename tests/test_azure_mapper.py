from datetime import datetime

import pyarrow as pa
import pytest

from focus.aws_mapper import normalize_aws
from focus.azure_mapper import normalize_azure, reconcile
from focus.schema import FOCUS_SCHEMA
from test_aws_mapper import build as build_aws

VM_ID = ("/subscriptions/a1b2c3d4-0000-4000-8000-000000000001/resourceGroups/rg-payments/"
         "providers/Microsoft.Compute/virtualMachines/payments-worker")

DEFAULT = {
    "BillingAccountId": "86115370",
    "SubscriptionId": "a1b2c3d4-0000-4000-8000-000000000001",
    "Date": datetime(2026, 9, 1),
    "ChargeType": "Usage",
    "PricingModel": "OnDemand",
    "MeterCategory": "Virtual Machines",
    "UnitOfMeasure": "1 Hour",
    "ResourceId": VM_ID,
    "ResourceLocation": "centralindia",
    "Quantity": 24.0,
    "PayGPrice": 0.192,
    "EffectivePrice": 0.192,
    "CostInBillingCurrency": 4.608,
    "BillingCurrency": "USD",
    "Tags": '{"team": "Payments", "env": "prod", "tier": "premium"}',
}


def build(*overrides) -> pa.Table:
    rows = [{**DEFAULT, **o} for o in overrides]
    return pa.table({k: [r[k] for r in rows] for k in DEFAULT})


def first(table, col):
    return table[col][0].as_py()


def test_schema_matches_focus_schema():
    assert normalize_azure(build({})).schema.equals(FOCUS_SCHEMA)


def test_on_demand_vm_row():
    out = normalize_azure(build({}))
    assert first(out, "ProviderName") == "Microsoft"
    assert first(out, "ChargeCategory") == "Usage"
    assert first(out, "PricingCategory") == "Standard"
    assert first(out, "ServiceCategory") == "Compute"
    assert first(out, "ConsumedUnit") == "Hours"
    assert first(out, "ListCost") == pytest.approx(4.608)
    assert first(out, "EffectiveCost") == pytest.approx(4.608)
    assert first(out, "RegionId") == "centralindia"


def test_reservation_row_is_cheaper_than_list():
    out = normalize_azure(build({"PricingModel": "Reservation", "EffectivePrice": 0.1152,
                                 "CostInBillingCurrency": 2.7648}))
    assert first(out, "PricingCategory") == "Committed"
    assert first(out, "ListCost") == pytest.approx(4.608)
    assert first(out, "EffectiveCost") == pytest.approx(2.7648)
    assert first(out, "ListCost") > first(out, "EffectiveCost")


def test_storage_and_app_service_categories():
    out = normalize_azure(build(
        {"MeterCategory": "Storage", "UnitOfMeasure": "1 GB/Month"},
        {"MeterCategory": "Azure App Service"},
        {"MeterCategory": "SQL Database"},
    ))
    assert out["ServiceCategory"].to_pylist() == ["Storage", "Web", "Databases"]
    assert out["ConsumedUnit"].to_pylist() == ["GB-Months", "Hours", "Hours"]


def test_empty_tags_become_object():
    out = normalize_azure(build({"Tags": ""}))
    assert first(out, "Tags") == "{}"


def test_billing_period_and_charge_end():
    out = normalize_azure(build({"Date": datetime(2026, 12, 31)}))
    assert first(out, "BillingPeriodStart") == datetime(2026, 12, 1)
    assert first(out, "BillingPeriodEnd") == datetime(2027, 1, 1)
    assert first(out, "ChargePeriodEnd") == datetime(2027, 1, 1)


@pytest.mark.parametrize("override, message", [
    ({"ChargeType": "Purchase"}, "Unmapped"),
    ({"PricingModel": "Spot"}, "Unmapped"),
    ({"MeterCategory": "Quantum Computing"}, "Unmapped"),
    ({"UnitOfMeasure": "1 Parsec"}, "Unmapped"),
])
def test_unknown_values_fail(override, message):
    with pytest.raises(ValueError, match=message):
        normalize_azure(build(override))


def test_missing_column_fails():
    raw = build({}).drop_columns(["PayGPrice"])
    with pytest.raises(ValueError, match="missing columns"):
        normalize_azure(raw)


def test_reconcile_passes_and_detects_drift():
    raw = build({}, {"CostInBillingCurrency": 1.0})
    out = normalize_azure(raw)
    reconcile(raw, out)
    broken = out.set_column(out.schema.get_field_index("BilledCost"), "BilledCost",
                            pa.array([0.0, 0.0], pa.float64()))
    with pytest.raises(AssertionError):
        reconcile(raw, broken)


def test_aws_and_azure_outputs_have_identical_schema_and_comparable_values():
    aws = normalize_aws(build_aws({"line_item_line_item_type": "SavingsPlanCoveredUsage",
                                   "savings_plan_savings_plan_effective_cost": 3.31776}))
    az = normalize_azure(build({"PricingModel": "Reservation", "CostInBillingCurrency": 2.7648}))
    assert aws.schema.equals(az.schema)
    for col in ["ChargeCategory", "PricingCategory", "ServiceCategory", "ConsumedUnit",
                "Tags", "BillingCurrency"]:
        assert aws[col][0].as_py() == az[col][0].as_py(), col
    for col in ["ConsumedQuantity", "ListUnitPrice", "ListCost"]:
        assert aws[col][0].as_py() == pytest.approx(az[col][0].as_py()), col
