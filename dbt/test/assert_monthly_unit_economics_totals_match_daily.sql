with expected as (

    select
        usage_month,
        tier,
        sum(daily_active_users) as active_user_days,
        sum(api_calls) as api_calls,
        sum(allocated_shared_cost) as allocated_shared_cost,
        sum(unallocated_shared_cost) as unallocated_shared_cost
    from {{ ref('vw_daily_unit_economics') }}
    group by usage_month, tier

)

select
    expected.usage_month,
    expected.tier
from expected
full outer join {{ ref('vw_monthly_unit_economics') }} as actual
    on expected.usage_month = actual.usage_month
   and expected.tier = actual.tier
where expected.usage_month is null
   or actual.usage_month is null
   or expected.active_user_days != actual.active_user_days
   or expected.api_calls != actual.api_calls
   or abs(expected.allocated_shared_cost - actual.allocated_shared_cost) > 0.000001
   or abs(expected.unallocated_shared_cost - actual.unallocated_shared_cost) > 0.000001
