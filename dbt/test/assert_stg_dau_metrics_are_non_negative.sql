select *
from {{ ref('stg_dau') }}
where daily_active_users < 0
   or api_calls < 0
