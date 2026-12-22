"""
Create a local DuckDB warehouse for the normalized FOCUS data.

Run from repo root after generating normalized Parquet:
    python scripts/setup_warehouse.py
"""
import argparse
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]


def _parquet_view(con: duckdb.DuckDBPyConnection, name: str, path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(f"Required Parquet file not found: {path}")
    quoted = path.as_posix().replace("'", "''")
    con.execute(f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_parquet('{quoted}')")


def setup_warehouse(root: Path = ROOT, db_path: Path | None = None) -> Path:
    root = root.resolve()
    warehouse_dir = root / "warehouse"
    warehouse_dir.mkdir(parents=True, exist_ok=True)
    db_path = (db_path or warehouse_dir / "finops.duckdb").resolve()

    focus_dir = root / "data" / "focus"
    telemetry_path = root / "data" / "raw" / "telemetry" / "daily_active_users.parquet"

    con = duckdb.connect(str(db_path))
    try:
        _parquet_view(con, "focus_all", focus_dir / "focus_all.parquet")
        con.execute("""
            CREATE OR REPLACE VIEW focus_usage AS
            SELECT * FROM focus_all
            WHERE ChargeCategory = 'Usage'
        """)
        con.execute("""
            CREATE OR REPLACE VIEW daily_provider_cost AS
            SELECT CAST(ChargePeriodStart AS DATE) AS cost_date,
                   ProviderName,
                   ROUND(SUM(ListCost), 4) AS list_cost,
                   ROUND(SUM(BilledCost), 4) AS billed_cost,
                   ROUND(SUM(EffectiveCost), 4) AS effective_cost
            FROM focus_all
            GROUP BY 1, 2
        """)
        con.execute("""
            CREATE OR REPLACE VIEW monthly_provider_cost AS
            SELECT CAST(BillingPeriodStart AS DATE) AS billing_month,
                   ProviderName,
                   ServiceCategory,
                   COUNT(*) AS charge_rows,
                   ROUND(SUM(ListCost), 4) AS list_cost,
                   ROUND(SUM(BilledCost), 4) AS billed_cost,
                   ROUND(SUM(EffectiveCost), 4) AS effective_cost
            FROM focus_all
            GROUP BY 1, 2, 3
        """)
        con.execute("""
            CREATE OR REPLACE VIEW daily_resource_cost AS
            SELECT CAST(ChargePeriodStart AS DATE) AS cost_date,
                   ProviderName,
                   ResourceId,
                   ServiceCategory,
                   ROUND(SUM(EffectiveCost), 4) AS effective_cost
            FROM focus_all
            GROUP BY 1, 2, 3, 4
        """)

        aws_path = focus_dir / "aws_focus.parquet"
        azure_path = focus_dir / "azure_focus.parquet"
        if aws_path.exists():
            _parquet_view(con, "focus_aws", aws_path)
        if azure_path.exists():
            _parquet_view(con, "focus_azure", azure_path)
        if telemetry_path.exists():
            _parquet_view(con, "telemetry", telemetry_path)

        con.execute("CHECKPOINT")
    finally:
        con.close()

    return db_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the FinOpsFlow DuckDB warehouse")
    parser.add_argument("--db", type=Path, default=ROOT / "warehouse" / "finops.duckdb")
    args = parser.parse_args()

    db_path = setup_warehouse(ROOT, args.db)
    print(f"Created DuckDB warehouse: {db_path}")

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        print("Views:")
        for (name,) in con.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'main'
            ORDER BY table_name
        """).fetchall():
            print(f"  - {name}")
        print(
            "Focus rows:",
            con.execute("SELECT COUNT(*) FROM focus_all").fetchone()[0],
        )
    finally:
        con.close()


if __name__ == "__main__":
    main()
