{{ config(materialized='view') }}

select
    usage_month,
    tier,
    sum(daily_active_users) as active_user_days,
    sum(api_calls) as api_calls,
    sum(allocated_database_cost) as allocated_database_cost,
    sum(allocated_compute_cost) as allocated_compute_cost,
    sum(allocated_shared_cost) as allocated_shared_cost,
    sum(unallocated_shared_cost) as unallocated_shared_cost,
    case
        when sum(daily_active_users) > 0
        then sum(allocated_shared_cost) / sum(daily_active_users)
        else 0.0
    end as shared_cost_per_active_user_day
from {{ ref('vw_daily_unit_economics') }}
group by usage_month, tier
