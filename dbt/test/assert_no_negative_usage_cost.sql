-- Only Credit rows may be negative; usage must never be.
select *
from {{ ref('stg_focus') }}
where is_usage
  and (effective_cost < 0 or billed_cost < 0)
