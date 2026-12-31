{{ config(materialized='view') }}

with daily_usage as (

    select
        usage_date,
        tier,
        daily_active_users,
        api_calls
    from {{ ref('stg_dau') }}

),

daily_allocations as (

    select
        usage_date,
        tier,
        sum(allocated_shared_cost) filter (
            where service_category = 'Databases'
        ) as allocated_database_cost,
        sum(allocated_shared_cost) filter (
            where service_category = 'Compute'
        ) as allocated_compute_cost,
        sum(unallocated_shared_cost) as unallocated_shared_cost
    from {{ ref('fct_daily_shared_cost_allocation') }}
    group by usage_date, tier

),

dashboard_grain as (

    select usage_date, tier from daily_usage

    union

    select usage_date, tier from daily_allocations

)

select
    grain.usage_date,
    cast(date_trunc('month', grain.usage_date) as date) as usage_month,
    grain.tier,
    coalesce(usage.daily_active_users, 0) as daily_active_users,
    coalesce(usage.api_calls, 0) as api_calls,
    coalesce(allocations.allocated_database_cost, 0) as allocated_database_cost,
    coalesce(allocations.allocated_compute_cost, 0) as allocated_compute_cost,
    coalesce(allocations.allocated_database_cost, 0)
        + coalesce(allocations.allocated_compute_cost, 0) as allocated_shared_cost,
    coalesce(allocations.unallocated_shared_cost, 0) as unallocated_shared_cost,
    case
        when coalesce(usage.daily_active_users, 0) > 0
        then (
            coalesce(allocations.allocated_database_cost, 0)
            + coalesce(allocations.allocated_compute_cost, 0)
        ) / usage.daily_active_users
        else 0.0
    end as shared_cost_per_active_user
from dashboard_grain as grain
left join daily_usage as usage
    on grain.usage_date = usage.usage_date
   and grain.tier = usage.tier
left join daily_allocations as allocations
    on grain.usage_date = allocations.usage_date
   and grain.tier = allocations.tier
