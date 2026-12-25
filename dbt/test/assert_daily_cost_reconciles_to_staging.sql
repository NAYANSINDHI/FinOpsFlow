-- Every aggregated cost value must equal the staging fact it came from.
select
    abs(coalesce(staging.list_cost, 0) - coalesce(mart.list_cost, 0)) as list_delta,
    abs(coalesce(staging.billed_cost, 0) - coalesce(mart.billed_cost, 0)) as billed_delta,
    abs(coalesce(staging.effective_cost, 0) - coalesce(mart.effective_cost, 0)) as effective_delta
from
    (select
        sum(list_cost) as list_cost,
        sum(billed_cost) as billed_cost,
        sum(effective_cost) as effective_cost
     from {{ ref('stg_focus') }}) staging,
    (select
        sum(list_cost) as list_cost,
        sum(billed_cost) as billed_cost,
        sum(effective_cost) as effective_cost
     from {{ ref('fct_daily_cost') }}) mart
where list_delta > 0.01
   or billed_delta > 0.01
   or effective_delta > 0.01
