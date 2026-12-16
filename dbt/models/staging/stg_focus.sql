{{ config(materialized='table') }}

-- Staging: rename FOCUS columns to snake_case and add the derived columns every downstream
-- model needs. No business logic (allocation, unit economics) belongs here.

with source as (

    select * from {{ source('focus', 'focus_all') }}

),

renamed as (

    select
        ProviderName         as provider_name,
        PublisherName        as publisher_name,
        InvoiceIssuerName    as invoice_issuer_name,
        BillingAccountId     as billing_account_id,
        SubAccountId         as sub_account_id,
        BillingPeriodStart   as billing_period_start,
        BillingPeriodEnd     as billing_period_end,
        ChargePeriodStart    as charge_period_start,
        ChargePeriodEnd      as charge_period_end,
        ChargeCategory       as charge_category,
        PricingCategory      as pricing_category,
        ServiceName          as service_name,
        ServiceCategory      as service_category,
        ResourceId           as resource_id,
        RegionId             as region_id,
        ConsumedQuantity     as consumed_quantity,
        ConsumedUnit         as consumed_unit,
        ListUnitPrice        as list_unit_price,
        ListCost             as list_cost,
        BilledCost           as billed_cost,
        EffectiveCost        as effective_cost,
        BillingCurrency      as billing_currency,
        Tags                 as tags
    from source

),

enriched as (

    select
        *,
        cast(charge_period_start as date)                          as usage_date,
        cast(date_trunc('month', charge_period_start) as date)     as usage_month,

        -- business dimensions come from tags; missing tag -> 'Unallocated' (never dropped)
        coalesce(json_extract_string(tags, '$.team'), 'Unallocated') as team,
        coalesce(json_extract_string(tags, '$.tier'), 'Unallocated') as tier,
        coalesce(json_extract_string(tags, '$.env'),  'Unallocated') as env,
        (tags = '{}')                                              as is_untagged,

        (charge_category = 'Usage')                                as is_usage,
        -- money saved by commitments (Savings Plans / Reservations); only meaningful for usage rows
        case when charge_category = 'Usage'
             then list_cost - effective_cost else 0 end            as commitment_savings
    from renamed

)

select * from enriched
