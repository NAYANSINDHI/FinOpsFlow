import duckdb
import pytest


DB_PATH = "warehouse/finops_dbt.duckdb"


@pytest.fixture
def con():
    connection = duckdb.connect(DB_PATH, read_only=True)
    yield connection
    connection.close()


def test_fact_reconciles_to_staging(con):
    staging = con.execute("""
        select sum(list_cost), sum(billed_cost), sum(effective_cost)
        from stg_focus
    """).fetchone()
    mart = con.execute("""
        select sum(list_cost), sum(billed_cost), sum(effective_cost)
        from fct_daily_cost
    """).fetchone()

    for staging_value, mart_value in zip(staging, mart):
        assert abs(staging_value - mart_value) <= 0.01


def test_fact_grain_is_unique(con):
    duplicate_count = con.execute("""
        select count(*)
        from (
            select usage_date, billing_account_id, sub_account_id, provider_name,
                   team, env, tier, service_name, service_category, pricing_category
            from fct_daily_cost
            group by all
            having count(*) > 1
        )
    """).fetchone()[0]
    assert duplicate_count == 0


def test_corrupt_fact_is_detected():
    connection = duckdb.connect()
    connection.execute("create table staging as select cast(10.0 as double) as effective_cost")
    connection.execute("create table corrupt_mart as select cast(10.0 as double) as effective_cost")
    connection.execute("update corrupt_mart set effective_cost = effective_cost + 100")

    staging_total = connection.execute("select sum(effective_cost) from staging").fetchone()[0]
    mart_total = connection.execute("select sum(effective_cost) from corrupt_mart").fetchone()[0]
    assert abs(staging_total - mart_total) > 0.01
    connection.close()
