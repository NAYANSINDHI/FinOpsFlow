select
    usage_date,
    tier,
    count(*) as row_count
from {{ ref('vw_daily_unit_economics') }}
group by usage_date, tier
having count(*) > 1
