{{ config(materialized='table') }}

select distinct
    team,
    env,
    tier
from {{ ref('stg_focus') }}
