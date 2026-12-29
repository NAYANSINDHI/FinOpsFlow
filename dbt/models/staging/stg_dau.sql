{{ config(materialized='table') }}

with source as (

    select * from {{ source('telemetry', 'daily_active_users') }}

)

select
    cast(date as date) as usage_date,
    lower(trim(cast(tier as varchar))) as tier,
    cast(daily_active_users as bigint) as daily_active_users,
    cast(api_calls as bigint) as api_calls
from source
