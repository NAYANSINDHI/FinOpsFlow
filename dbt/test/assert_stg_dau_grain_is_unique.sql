select
    usage_date,
    tier,
    count(*) as row_count
from {{ ref('stg_dau') }}
group by usage_date, tier
having count(*) > 1
