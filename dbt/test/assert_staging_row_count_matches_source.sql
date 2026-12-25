-- No rows lost or duplicated between the FOCUS Parquet files and staging.
select src.n as source_rows, stg.n as staging_rows
from (select count(*) as n from {{ source('focus', 'focus_all') }}) as src,
     (select count(*) as n from {{ ref('stg_focus') }}) as stg
where src.n != stg.n
