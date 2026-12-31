with expected as (

    select
        usage_date,
        sum(allocated_shared_cost) as allocated_shared_cost,
        sum(unallocated_shared_cost) as unallocated_shared_cost
    from {{ ref('fct_daily_shared_cost_allocation') }}
    group by usage_date

),

actual as (

    select
        usage_date,
        sum(allocated_shared_cost) as allocated_shared_cost,
        sum(unallocated_shared_cost) as unallocated_shared_cost
    from {{ ref('vw_daily_unit_economics') }}
    group by usage_date

)

select
    expected.usage_date,
    expected.allocated_shared_cost as expected_allocated,
    actual.allocated_shared_cost as actual_allocated,
    expected.unallocated_shared_cost as expected_unallocated,
    actual.unallocated_shared_cost as actual_unallocated
from expected
full outer join actual
    on expected.usage_date = actual.usage_date
where expected.usage_date is null
   or actual.usage_date is null
   or abs(expected.allocated_shared_cost - actual.allocated_shared_cost) > 0.000001
   or abs(expected.unallocated_shared_cost - actual.unallocated_shared_cost) > 0.000001
