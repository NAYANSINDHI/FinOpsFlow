-- Every charge must end after it starts.
select *
from {{ ref('stg_focus') }}
where charge_period_end <= charge_period_start
