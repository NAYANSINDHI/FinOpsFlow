{{ config(materialized='table') }}

with shared_costs as (

    select
        usage_date,
        service_category,
        sum(effective_cost) as total_shared_cost
    from {{ ref('stg_focus') }}
    where tier = 'shared'
      and service_category in ('Databases', 'Compute')
      and is_usage
    group by usage_date, service_category

),

daily_dau as (

    select
        usage_date,
        sum(daily_active_users) as total_active_users
    from {{ ref('stg_dau') }}
    group by usage_date

),

allocated_costs as (

    select
        costs.usage_date,
        costs.service_category,
        dau.tier,
        dau.daily_active_users,
        daily_dau.total_active_users,
        costs.total_shared_cost,
        dau.daily_active_users / nullif(daily_dau.total_active_users, 0) as allocation_pct,
        costs.total_shared_cost
            * dau.daily_active_users
            / nullif(daily_dau.total_active_users, 0) as allocated_shared_cost,
        0.0 as unallocated_shared_cost
    from shared_costs as costs
    inner join daily_dau
        on costs.usage_date = daily_dau.usage_date
    inner join {{ ref('stg_dau') }} as dau
        on costs.usage_date = dau.usage_date
    where daily_dau.total_active_users > 0
      and dau.daily_active_users > 0

),

unallocated_costs as (

    select
        costs.usage_date,
        costs.service_category,
        'unallocated' as tier,
        0 as daily_active_users,
        coalesce(daily_dau.total_active_users, 0) as total_active_users,
        costs.total_shared_cost,
        0.0 as allocation_pct,
        0.0 as allocated_shared_cost,
        costs.total_shared_cost as unallocated_shared_cost
    from shared_costs as costs
    left join daily_dau
        on costs.usage_date = daily_dau.usage_date
    where coalesce(daily_dau.total_active_users, 0) = 0

)

select
    usage_date,
    service_category,
    tier,
    daily_active_users,
    total_active_users,
    total_shared_cost,
    allocation_pct,
    allocated_shared_cost,
    unallocated_shared_cost,
    case
        when daily_active_users > 0
        then allocated_shared_cost / daily_active_users
        else 0.0
    end as shared_cost_per_active_user
from allocated_costs

union all

select
    usage_date,
    service_category,
    tier,
    daily_active_users,
    total_active_users,
    total_shared_cost,
    allocation_pct,
    allocated_shared_cost,
    unallocated_shared_cost,
    0.0 as shared_cost_per_active_user
from unallocated_costs
