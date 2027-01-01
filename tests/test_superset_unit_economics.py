import re
from pathlib import Path

import duckdb


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "warehouse" / "finops_dbt.duckdb"
QUERIES_PATH = ROOT / "superset" / "unit_economics_queries.sql"


def _chart_statements() -> list[str]:
    sql = QUERIES_PATH.read_text(encoding="utf-8")
    sql = re.sub(r"^--.*$", "", sql, flags=re.M)
    return [statement.strip() for statement in sql.split(";") if statement.strip()]


def test_superset_chart_queries_execute_and_reconcile():
    assert len(_chart_statements()) == 7

    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        statements = _chart_statements()
        total_cost = con.execute(statements[0]).fetchone()[0]
        active_user_days = con.execute(statements[1]).fetchone()[0]
        cost_per_user_day = con.execute(statements[2]).fetchone()[0]
        dau_rows = con.execute(statements[3]).fetchall()
        monthly_rows = con.execute(statements[6]).fetchall()

        view_total = con.execute(
            "select round(sum(allocated_shared_cost), 2) "
            "from vw_daily_unit_economics"
        ).fetchone()[0]
        view_active_user_days = con.execute(
            "select sum(daily_active_users) from vw_daily_unit_economics"
        ).fetchone()[0]

        assert abs(total_cost - view_total) <= 0.01
        assert active_user_days == view_active_user_days
        assert cost_per_user_day > 0
        assert dau_rows
        assert monthly_rows
    finally:
        con.close()
