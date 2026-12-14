"""
Normalization Audit (mid-project review evidence).

Proves that an AWS EC2 instance and an Azure VM, normalized independently,
land in the identical FOCUS schema and are directly comparable.

Run from repo root after `python -m focus.pipeline`:
    python scripts/normalization_audit.py
"""
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
FOCUS = ROOT / "data" / "focus"


def p(name: str) -> str:
    return (FOCUS / name).as_posix()


con = duckdb.connect()

# ---- 1. Schema parity -------------------------------------------------------
aws_schema = con.sql(f"DESCRIBE SELECT * FROM '{p('aws_focus.parquet')}'").fetchall()
az_schema = con.sql(f"DESCRIBE SELECT * FROM '{p('azure_focus.parquet')}'").fetchall()
aws_cols = [(r[0], r[1]) for r in aws_schema]
az_cols = [(r[0], r[1]) for r in az_schema]
assert aws_cols == az_cols, "AWS and Azure FOCUS schemas differ!"
print(f"[1] Schema parity: PASS ({len(aws_cols)} identical columns and types)\n")

# ---- 2. Same workload, both clouds -----------------------------------------
pair = con.sql(f"""
    SELECT * FROM '{p('focus_all.parquet')}'
    WHERE ChargePeriodStart = TIMESTAMP '2026-09-01'
      AND (ResourceId = 'i-0a1payments01' OR ResourceId LIKE '%/virtualMachines/payments-worker')
    ORDER BY ProviderName
""").df()
assert len(pair) == 2, f"Expected 2 rows (one per cloud), got {len(pair)}"

view = pair.T
view.columns = ["AWS EC2 (m5.xlarge)", "Azure VM (D4s v5)"]
print("[2] Same workload (Payments, 24 hours, 2026-09-01) in FOCUS:\n")
print(view.to_string())

aws_row, az_row = pair.iloc[0], pair.iloc[1]
for col in ["ChargeCategory", "PricingCategory", "ServiceCategory", "ConsumedUnit", "Tags"]:
    assert aws_row[col] == az_row[col], f"{col} differs"
assert abs(aws_row["ListCost"] - az_row["ListCost"]) < 1e-9
assert abs(aws_row["EffectiveCost"] - 3.31776) < 1e-6
assert abs(az_row["EffectiveCost"] - 2.7648) < 1e-6
saving = 1 - az_row["EffectiveCost"] / aws_row["EffectiveCost"]
print(f"\n    ListCost identical, categories identical. Azure reservation is {saving:.0%} cheaper "
      f"than the AWS Savings Plan for this workload.\n")

# ---- 3. Totals by provider and category ------------------------------------
print("[3] EffectiveCost by provider and service category:\n")
print(con.sql(f"""
    SELECT ProviderName, ServiceCategory, COUNT(*) AS rows, ROUND(SUM(EffectiveCost), 2) AS effective_cost
    FROM '{p('focus_all.parquet')}'
    WHERE ChargeCategory = 'Usage'
    GROUP BY 1, 2 ORDER BY 1, 4 DESC
""").df().to_string(index=False))

# ---- 4. Savings from commitments -------------------------------------------
print("\n[4] List vs effective cost (Usage rows):\n")
print(con.sql(f"""
    SELECT ProviderName, PricingCategory,
           ROUND(SUM(ListCost), 2) AS list_cost, ROUND(SUM(EffectiveCost), 2) AS effective_cost,
           ROUND(100 * (1 - SUM(EffectiveCost) / SUM(ListCost)), 1) AS discount_pct
    FROM '{p('focus_all.parquet')}'
    WHERE ChargeCategory = 'Usage'
    GROUP BY 1, 2 ORDER BY 1, 2
""").df().to_string(index=False))

print("\nAudit complete.")
