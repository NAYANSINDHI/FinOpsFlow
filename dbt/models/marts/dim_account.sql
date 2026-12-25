{{ config(materialized='table') }}

select distinct
    billing_account_id,
    sub_account_id,
    provider_name
from {{ ref('stg_focus') }}
where billing_account_id is not null
