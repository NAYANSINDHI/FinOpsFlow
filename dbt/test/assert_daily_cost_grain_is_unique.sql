select
    usage_date,
    billing_account_id,
    sub_account_id,
    provider_name,
    team,
    env,
    tier,
    service_name,
    service_category,
    pricing_category,
    count(*) as duplicate_count
from {{ ref('fct_daily_cost') }}
group by all
having count(*) > 1
