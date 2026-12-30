with source_costs as (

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

allocations as (

    select
        usage_date,
        service_category,
        sum(allocated_shared_cost) + sum(unallocated_shared_cost) as accounted_cost
    from {{ ref('fct_daily_shared_cost_allocation') }}
    group by usage_date, service_category

)

select
    source_costs.usage_date,
    source_costs.service_category,
    source_costs.total_shared_cost,
    allocations.accounted_cost
from source_costs
left join allocations
    on source_costs.usage_date = allocations.usage_date
   and source_costs.service_category = allocations.service_category
where allocations.accounted_cost is null
   or abs(source_costs.total_shared_cost - allocations.accounted_cost) > 0.000001
