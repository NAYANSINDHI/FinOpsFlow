select
    usage_month,
    tier,
    count(*) as row_count
from {{ ref('vw_monthly_unit_economics') }}
group by usage_month, tier
having count(*) > 1
