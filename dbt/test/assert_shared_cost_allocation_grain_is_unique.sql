select
    usage_date,
    service_category,
    tier,
    count(*) as row_count
from {{ ref('fct_daily_shared_cost_allocation') }}
group by usage_date, service_category, tier
having count(*) > 1
