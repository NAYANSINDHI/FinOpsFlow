from datetime import datetime

import pyarrow as pa
import pyarrow.parquet as pq

from scripts.setup_warehouse import setup_warehouse
import duckdb


def test_setup_warehouse_creates_olap_views(tmp_path):
    focus_dir = tmp_path / "data" / "focus"
    focus_dir.mkdir(parents=True)

    table = pa.table({
        "ProviderName": ["AWS", "Microsoft"],
        "BillingPeriodStart": pa.array([
            datetime(2026, 9, 1),
            datetime(2026, 9, 1),
        ], type=pa.timestamp("us")),
        "ChargePeriodStart": pa.array([
            datetime(2026, 9, 1),
            datetime(2026, 9, 1),
        ], type=pa.timestamp("us")),
        "ChargeCategory": ["Usage", "Usage"],
        "ServiceCategory": ["Compute", "Compute"],
        "ResourceId": ["i-1", "vm-1"],
        "ListCost": [4.0, 5.0],
        "BilledCost": [3.0, 4.0],
        "EffectiveCost": [3.0, 4.0],
    })
    pq.write_table(table, focus_dir / "focus_all.parquet")

    db_path = setup_warehouse(tmp_path)
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        assert con.execute("SELECT COUNT(*) FROM focus_all").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM focus_usage").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM daily_provider_cost").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM monthly_provider_cost").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM daily_resource_cost").fetchone()[0] == 2
    finally:
        con.close()
