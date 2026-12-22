{{ config(materialized='table') }}

select distinct
    service_name,
    service_category
from {{ ref('stg_focus') }}
where service_name is not null
