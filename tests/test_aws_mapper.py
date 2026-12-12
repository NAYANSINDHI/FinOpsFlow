from datetime import datetime

import pyarrow as pa
import pytest

from focus.aws_mapper import normalize_aws, reconcile
from focus.schema import FOCUS_SCHEMA

DEFAULT = {
    "bill_payer_account_id": "111111111111",
    "line_item_usage_account_id": "222222222222",
    "line_item_line_item_type": "Usage",
    "line_item_usage_start_date": datetime(2026, 9, 1),
    "line_item_usage_end_date": datetime(2026, 9, 2),
    "product_servicecode": "AmazonEC2",
    "product_region_code": "ap-south-1",
    "line_item_resource_id": "i-0a1payments01",
    "line_item_usage_type": "APS3-BoxUsage:m5.xlarge",
    "line_item_usage_amount": 24.0,
    "line_item_unblended_rate": 0.192,
    "line_item_unblended_cost": 4.608,
    "pricing_public_on_demand_cost": 4.608,
    "savings_plan_savings_plan_effective_cost": 0.0,
    "line_item_currency_code": "USD",
    "resource_tags": '{"user_team":"Payments","user_env":"prod","user_tier":"premium"}',
}


def build(*overrides) -> pa.Table:
    rows = [{**DEFAULT, **o} for o in overrides]
    return pa.table({k: [r[k] for r in rows] for k in DEFAULT})


def first(table, col):
    return table[col][0].as_py()


def test_schema_matches_focus_schema():
    out = normalize_aws(build({}))
    assert out.schema.equals(FOCUS_SCHEMA)


def test_on_demand_usage_row():
    out = normalize_aws(build({}))
    assert first(out, "ChargeCategory") == "Usage"
    assert first(out, "PricingCategory") == "Standard"
    assert first(out, "ServiceCategory") == "Compute"
    assert first(out, "ConsumedUnit") == "Hours"
    assert first(out, "BilledCost") == pytest.approx(4.608)
    assert first(out, "EffectiveCost") == pytest.approx(4.608)
    assert first(out, "ProviderName") == "AWS"


def test_savings_plan_row_uses_effective_cost():
    out = normalize_aws(build({
        "line_item_line_item_type": "SavingsPlanCoveredUsage",
        "savings_plan_savings_plan_effective_cost": 3.31776,
    }))
    assert first(out, "PricingCategory") == "Committed"
    assert first(out, "EffectiveCost") == pytest.approx(3.31776)
    assert first(out, "ListCost") == pytest.approx(4.608)
    assert first(out, "ListCost") > first(out, "EffectiveCost")


def test_tax_row():
    out = normalize_aws(build({
        "line_item_line_item_type": "Tax", "product_servicecode": "Tax",
        "line_item_usage_type": "Tax:GST", "line_item_resource_id": "",
        "product_region_code": "", "line_item_usage_amount": 0.0,
        "line_item_unblended_cost": 12.5, "pricing_public_on_demand_cost": 0.0,
        "resource_tags": "",
    }))
    assert first(out, "ChargeCategory") == "Tax"
    assert first(out, "PricingCategory") is None
    assert first(out, "ServiceCategory") == "Other"
    assert first(out, "ConsumedQuantity") is None
    assert first(out, "ConsumedUnit") is None
    assert first(out, "ResourceId") is None
    assert first(out, "RegionId") is None
    assert first(out, "BilledCost") == pytest.approx(12.5)


def test_credit_is_negative():
    out = normalize_aws(build({
        "line_item_line_item_type": "Credit", "product_servicecode": "Credit",
        "line_item_usage_type": "PromotionalCredit", "line_item_unblended_cost": -50.0,
    }))
    assert first(out, "ChargeCategory") == "Credit"
    assert first(out, "BilledCost") == pytest.approx(-50.0)


def test_nat_gateway_is_networking():
    out = normalize_aws(build({"line_item_usage_type": "APS3-NatGateway-Hours"}))
    assert first(out, "ServiceCategory") == "Networking"
    assert first(out, "ConsumedUnit") == "Hours"


def test_tags_prefix_removed_and_empty_becomes_object():
    out = normalize_aws(build({}, {"resource_tags": ""}))
    assert out["Tags"][0].as_py() == '{"team":"Payments","env":"prod","tier":"premium"}'
    assert out["Tags"][1].as_py() == "{}"


def test_global_region_is_null():
    out = normalize_aws(build({"product_region_code": "global"}))
    assert first(out, "RegionId") is None


def test_billing_period_boundaries():
    out = normalize_aws(build({"line_item_usage_start_date": datetime(2026, 11, 30),
                               "line_item_usage_end_date": datetime(2026, 12, 1)}))
    assert first(out, "BillingPeriodStart") == datetime(2026, 11, 1)
    assert first(out, "BillingPeriodEnd") == datetime(2026, 12, 1)
    out = normalize_aws(build({"line_item_usage_start_date": datetime(2026, 12, 31),
                               "line_item_usage_end_date": datetime(2027, 1, 1)}))
    assert first(out, "BillingPeriodEnd") == datetime(2027, 1, 1)


def test_unmapped_line_item_type_fails():
    with pytest.raises(ValueError, match="Unmapped"):
        normalize_aws(build({"line_item_line_item_type": "Fee"}))


def test_unknown_service_fails():
    with pytest.raises(ValueError, match="Unmapped"):
        normalize_aws(build({"product_servicecode": "AmazonQuantumLedger"}))


def test_unknown_usage_type_fails():
    with pytest.raises(ValueError, match="ConsumedUnit"):
        normalize_aws(build({"line_item_usage_type": "Mystery-Usage"}))


def test_reconcile_passes_and_detects_drift():
    raw = build({}, {"line_item_line_item_type": "SavingsPlanCoveredUsage",
                     "savings_plan_savings_plan_effective_cost": 3.0})
    out = normalize_aws(raw)
    reconcile(raw, out)
    broken = out.set_column(out.schema.get_field_index("BilledCost"), "BilledCost",
                            pa.array([0.0, 0.0], pa.float64()))
    with pytest.raises(AssertionError):
        reconcile(raw, broken)
