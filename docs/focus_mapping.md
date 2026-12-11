This is the most important Day 1 task. It becomes the blueprint for Days 7–8 and your proof at the mid-review. Read the FOCUS 1.0 column list at focus.finops.org first, then write this table in the file:

FOCUS column	AWS CUR 2.0 source	Azure source
ProviderName	constant AWS	constant Microsoft
BillingAccountId	bill_payer_account_id	BillingAccountId
SubAccountId	line_item_usage_account_id	SubscriptionId
ChargePeriodStart	line_item_usage_start_date	Date
ChargeCategory	derived from line_item_line_item_type (Usage, Tax, Credit…)	derived from ChargeType
ServiceName	product_servicecode	MeterCategory
ServiceCategory	lookup table (Compute, Storage, Databases, Networking)	same lookup table
ResourceId	line_item_resource_id	ResourceId
RegionId	product_region_code	ResourceLocation
ConsumedQuantity	line_item_usage_amount	Quantity
ListCost	pricing_public_on_demand_cost	PayGPrice × Quantity
BilledCost	line_item_unblended_cost	CostInBillingCurrency (actual cost export)
EffectiveCost	unblended for on-demand; savings_plan_savings_plan_effective_cost or reservation_effective_cost when covered	CostInBillingCurrency (amortized cost export)
BillingCurrency	line_item_currency_code	BillingCurrency
Tags	resource_tags	Tags (JSON)