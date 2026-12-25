select *
from {{ ref('fct_daily_cost') }}
where usage_effective_cost < 0
