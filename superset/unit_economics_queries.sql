-- Core SQL for the "FinOpsFlow Unit Economics" Apache Superset dashboard.
-- Run these against the database connection whose DuckDB URI is
-- duckdb:////app/finopsflow/warehouse/finops_dbt.duckdb.

-- 1. KPI: total allocated shared cost
select
    round(sum(allocated_shared_cost), 2) as total_allocated_shared_cost
from vw_daily_unit_economics;

-- 2. KPI: total daily active users represented in the selected period
select
    sum(daily_active_users) as active_user_days
from vw_daily_unit_economics;

-- 3. KPI: cost per active user-day
select
    case
        when sum(daily_active_users) > 0
        then sum(allocated_shared_cost) / sum(daily_active_users)
        else 0
    end as cost_per_active_user_day
from vw_daily_unit_economics;

-- 4. DAU trend by tier
select
    usage_date,
    tier,
    sum(daily_active_users) as daily_active_users
from vw_daily_unit_economics
group by usage_date, tier
order by usage_date, tier;

-- 5. Cost trend by tier
select
    usage_date,
    tier,
    sum(allocated_database_cost) as allocated_database_cost,
    sum(allocated_compute_cost) as allocated_compute_cost,
    sum(allocated_shared_cost) as allocated_shared_cost
from vw_daily_unit_economics
group by usage_date, tier
order by usage_date, tier;

-- 6. Cost per active user trend by tier
select
    usage_date,
    tier,
    sum(allocated_shared_cost)
        / nullif(sum(daily_active_users), 0) as cost_per_active_user
from vw_daily_unit_economics
group by usage_date, tier
order by usage_date, tier;

-- 7. Monthly tier table
select
    usage_month,
    tier,
    active_user_days,
    api_calls,
    allocated_database_cost,
    allocated_compute_cost,
    allocated_shared_cost,
    unallocated_shared_cost,
    shared_cost_per_active_user_day
from vw_monthly_unit_economics
order by usage_month, tier;
