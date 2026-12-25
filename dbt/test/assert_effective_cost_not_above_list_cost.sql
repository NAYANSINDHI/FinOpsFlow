-- FOCUS rule: a discounted (effective) price can never exceed the public list price for usage.
-- Tolerance of 0.001 (a tenth of a cent) absorbs rounding: source quantities and costs are each
-- rounded to 6 decimals independently, so they can differ by a few millionths of a dollar.
select *
from {{ ref('stg_focus') }}
where is_usage
  and effective_cost > list_cost + 0.001
