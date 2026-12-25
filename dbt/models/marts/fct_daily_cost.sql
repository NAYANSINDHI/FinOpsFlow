{{ config(materialized='table') }}

select
    usage_date,
    usage_month,
    billing_account_id,
    sub_account_id,
    provider_name,
    team,
    env,
    tier,
    service_name,
    service_category,
    pricing_category,
    sum(list_cost) as list_cost,
    sum(billed_cost) as billed_cost,
    sum(effective_cost) as effective_cost,
    sum(effective_cost) filter (where is_usage) as usage_effective_cost,
    sum(commitment_savings) as commitment_savings,
    sum(consumed_quantity) filter (where is_usage) as consumed_quantity,
    sum(case when is_usage then 1 else 0 end) as usage_row_count,
    sum(case when is_untagged then effective_cost else 0 end) as unallocated_cost,
    count(*) as charge_row_count
from {{ ref('stg_focus') }}
group by
    usage_date,
    usage_month,
    billing_account_id,
    sub_account_id,
    provider_name,
    team,
    env,
    tier,
    service_name,
    service_category,
    pricing_category
