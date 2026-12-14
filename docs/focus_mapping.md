# FOCUS 1.0 Mapping — FinOpsFlow

This document defines how raw AWS CUR 2.0 and Azure cost export columns are mapped to the
FinOps Open Cost and Usage Specification (FOCUS) 1.0. It is the contract for
`focus/aws_mapper.py` and `focus/azure_mapper.py`, and the reference for the mid-project
Normalization Audit.

Spec reference: https://focus.finops.org

## 1. Scope

FinOpsFlow implements the core FOCUS columns needed for cost allocation and unit economics.
Columns not listed here are out of scope for this project.

## 2. Column mapping

| FOCUS column | Type | AWS CUR 2.0 source | Azure cost export source |
|---|---|---|---|
| ProviderName | String | constant `AWS` | constant `Microsoft` |
| PublisherName | String | constant `AWS` | constant `Microsoft` |
| InvoiceIssuerName | String | constant `AWS` | constant `Microsoft` |
| BillingAccountId | String | `bill_payer_account_id` | `BillingAccountId` |
| SubAccountId | String | `line_item_usage_account_id` | `SubscriptionId` |
| BillingPeriodStart | DateTime | first day of month of `line_item_usage_start_date` | first day of month of `Date` |
| BillingPeriodEnd | DateTime | first day of next month | first day of next month |
| ChargePeriodStart | DateTime | `line_item_usage_start_date` | `Date` |
| ChargePeriodEnd | DateTime | `line_item_usage_end_date` | `Date` + 1 day |
| ChargeCategory | String | derived from `line_item_line_item_type` (rule 3.1) | derived from `ChargeType` (rule 3.1) |
| PricingCategory | String | derived from `line_item_line_item_type` (rule 3.2) | derived from `PricingModel` (rule 3.2) |
| ServiceName | String | `product_servicecode` → display name (rule 3.4) | `MeterCategory` |
| ServiceCategory | String | lookup on `product_servicecode` (rule 3.4) | lookup on `MeterCategory` (rule 3.4) |
| ResourceId | String | `line_item_resource_id` (empty → NULL) | `ResourceId` |
| RegionId | String | `product_region_code` (`global`/empty → NULL) | `ResourceLocation` |
| ConsumedQuantity | Decimal | `line_item_usage_amount` (Usage rows only) | `Quantity` |
| ConsumedUnit | String | derived from `line_item_usage_type` (rule 3.5) | derived from `UnitOfMeasure` (rule 3.5) |
| ListUnitPrice | Decimal | `line_item_unblended_rate` (Usage rows only) | `PayGPrice` |
| ListCost | Decimal | `pricing_public_on_demand_cost` | `PayGPrice × Quantity` |
| BilledCost | Decimal | rule 3.3 | `CostInBillingCurrency` |
| EffectiveCost | Decimal | rule 3.3 | `CostInBillingCurrency` |
| BillingCurrency | String | `line_item_currency_code` | `BillingCurrency` |
| Tags | JSON | `resource_tags`, `user_` prefix removed (rule 3.6) | `Tags` (rule 3.6) |

## 3. Derivation rules

### 3.1 ChargeCategory

| AWS `line_item_line_item_type` | Azure `ChargeType` | FOCUS ChargeCategory |
|---|---|---|
| `Usage` | `Usage` | `Usage` |
| `SavingsPlanCoveredUsage` | — | `Usage` |
| `Tax` | — | `Tax` |
| `Credit` | — | `Credit` |
| anything else | anything else | fail validation (unmapped value) |

### 3.2 PricingCategory

| Source value | FOCUS PricingCategory |
|---|---|
| AWS `Usage` | `Standard` |
| AWS `SavingsPlanCoveredUsage` | `Committed` |
| Azure `PricingModel = OnDemand` | `Standard` |
| Azure `PricingModel = Reservation` | `Committed` |
| Tax / Credit rows | NULL |

### 3.3 BilledCost and EffectiveCost (AWS)

| Line item type | BilledCost | EffectiveCost |
|---|---|---|
| `Usage` | `line_item_unblended_cost` | `line_item_unblended_cost` |
| `SavingsPlanCoveredUsage` | `savings_plan_savings_plan_effective_cost` | `savings_plan_savings_plan_effective_cost` |
| `Tax` | `line_item_unblended_cost` | `line_item_unblended_cost` |
| `Credit` | `line_item_unblended_cost` (negative) | `line_item_unblended_cost` (negative) |

**Project simplification:** real CUR files contain separate Savings Plan fee and negation
rows, and real Azure "actual cost" exports bill a reservation as a separate purchase row.
The sample data has no such rows, so covered usage is billed at its discounted effective
cost, and the Azure export is treated as an amortized view (BilledCost = EffectiveCost).
`ListCost − EffectiveCost` therefore equals the savings from commitments.

### 3.4 ServiceName and ServiceCategory

| AWS `product_servicecode` | ServiceName | ServiceCategory |
|---|---|---|
| AmazonEC2 | Amazon Elastic Compute Cloud | Compute |
| AmazonRDS | Amazon Relational Database Service | Databases |
| AmazonS3 | Amazon Simple Storage Service | Storage |
| AWSLambda | AWS Lambda | Compute |
| AmazonCloudFront | Amazon CloudFront | Networking |
| AmazonDynamoDB | Amazon DynamoDB | Databases |
| Tax / Credit | (as is) | Other |

| Azure `MeterCategory` | ServiceCategory |
|---|---|
| Virtual Machines | Compute |
| SQL Database | Databases |
| Storage | Storage |
| Azure App Service | Web |

Exception: AWS rows with `line_item_usage_type` containing `NatGateway` map to
ServiceCategory `Networking` even though their service code is AmazonEC2.

This lookup lives in `focus/service_category.csv`. Any service code not in the file fails
validation, so new services are never silently miscategorized.

### 3.5 ConsumedUnit

| Source pattern | FOCUS ConsumedUnit |
|---|---|
| AWS usage type contains `BoxUsage`, `InstanceUsage`, `NatGateway-Hours` | `Hours` |
| AWS usage type contains `TimedStorage` | `GB-Months` |
| AWS usage type contains `Lambda-GB-Second` | `GB-Seconds` |
| AWS usage type contains `DataTransfer` | `GB` |
| AWS usage type contains `WriteRequestUnits` | `Requests` |
| Azure `1 Hour` | `Hours` |
| Azure `1 GB/Month` | `GB-Months` |

### 3.6 Tags

Both providers are normalized to a flat JSON object with the keys `team`, `env`, `tier`,
written in **canonical form**: compact (no spaces) with keys sorted alphabetically, e.g.
`{"env":"prod","team":"Payments","tier":"premium"}`. Without this, the same tags formatted
differently by each cloud would be treated as different values in GROUP BY and joins.

- AWS: the `user_` prefix is removed from keys, then canonicalized.
- Azure: canonicalized as is.
- Empty string or NULL → `{}` (untagged). Untagged cost is shown as "Unallocated"
  downstream; it is never dropped.
- Invalid JSON fails the run.

## 4. Validation rules (focus/validate.py)

1. Every column in section 2 exists with the stated type.
2. ChargeCategory, PricingCategory and ServiceCategory contain only allowed values.
3. BilledCost, EffectiveCost and ChargePeriodStart are never NULL.
4. ChargePeriodEnd > ChargePeriodStart.
5. EffectiveCost ≤ ListCost for Usage rows.
6. Reconciliation: total BilledCost after normalization equals the total computed from the
   raw file using rule 3.3, to within 0.01 USD.
7. Row count after normalization equals row count of the raw file (no rows lost or duplicated).

## 5. Audit example (mid-project review)

The same workload on both clouds — a 4-vCPU, 16 GB general-purpose VM running 24 hours for
the Payments team on 2026-09-01 — lands in an identical FOCUS shape:

| FOCUS column | AWS EC2 (m5.xlarge) | Azure VM (D4s v5) |
|---|---|---|
| ProviderName | AWS | Microsoft |
| ChargeCategory | Usage | Usage |
| PricingCategory | Committed (Savings Plan) | Committed (Reservation) |
| ServiceCategory | Compute | Compute |
| ConsumedQuantity / Unit | 24 Hours | 24 Hours |
| ListUnitPrice | 0.192 | 0.192 |
| ListCost | 4.608 | 4.608 |
| EffectiveCost | 3.318 | 2.765 |
| Tags | {"env":"prod","team":"Payments","tier":"premium"} | {"env":"prod","team":"Payments","tier":"premium"} |

Same schema, same units, directly comparable: the Azure reservation is about 17% cheaper
than the AWS Savings Plan for this workload.
