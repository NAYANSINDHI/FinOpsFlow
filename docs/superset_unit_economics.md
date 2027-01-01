# Superset Unit Economics Dashboard Scaffold

The chart SQL in `superset/unit_economics_queries.sql` uses the dbt outputs
`vw_daily_unit_economics` and `vw_monthly_unit_economics`. It intentionally does
not read raw CSV or temporary allocation logic.

## Prerequisites

1. Build the dbt models:

   ```powershell
   cd dbt
   dbt build --profiles-dir .
   cd ..
   ```

2. Start Superset:

   ```powershell
   docker compose up -d --build
   ```

## Database connection

In Superset, open **Settings > Database Connections > + Database > Other** and
set the SQLAlchemy URI to:

```text
duckdb:////app/finopsflow/warehouse/finops_dbt.duckdb
```

Name the connection **FinOpsFlow dbt DuckDB** and test it. The warehouse is
mounted in the Superset container at
`/app/finopsflow/warehouse/finops_dbt.duckdb`.

## Datasets

Add these datasets from the connection's `main` schema:

- `vw_daily_unit_economics`
- `vw_monthly_unit_economics`

Useful dataset column roles:

| Column | Chart use |
| --- | --- |
| `usage_date` | Time axis for daily charts |
| `usage_month` | Time axis for monthly charts |
| `tier` | Series/group dimension |
| `daily_active_users` | DAU trend |
| `allocated_shared_cost` | Shared-cost total |
| `shared_cost_per_active_user` | Daily cost-per-user line |
| `active_user_days` | Monthly activity total |
| `shared_cost_per_active_user_day` | Monthly unit-cost line |

## Dashboard charts

Create a dashboard named **FinOpsFlow Unit Economics** and add:

1. **Allocated Shared Cost**: big-number aggregation of
   `SUM(allocated_shared_cost)`.
2. **Active User-Days**: big-number aggregation of
   `SUM(daily_active_users)`.
3. **Cost per Active User-Day**: big number calculated as
   `SUM(allocated_shared_cost) / SUM(daily_active_users)`.
4. **Daily Active Users**: line chart with `usage_date` on the x-axis,
   `daily_active_users` on the y-axis, and `tier` as the series.
5. **Allocated Shared Cost by Tier**: stacked line or bar chart with
   `usage_date`, `tier`, and `allocated_database_cost`/`allocated_compute_cost`.
6. **Cost per Active User**: line chart with `usage_date`, `tier`, and
   `shared_cost_per_active_user`.
7. **Monthly Unit Economics**: table using `vw_monthly_unit_economics`.

The chart definitions and tested SQL are in
[`superset/unit_economics_queries.sql`](../superset/unit_economics_queries.sql).

## Filters

Set dashboard native filters for:

- `usage_date` using the daily view
- `usage_month` using the monthly view
- `tier` using both views

## Refresh and validation

After dbt changes, rerun `dbt build --profiles-dir .` in `dbt/`, refresh
dataset metadata in Superset, and confirm chart totals reconcile to
`vw_daily_unit_economics`.
