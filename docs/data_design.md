Decide these now so the generators on Days 2–6 stay consistent:

Time range: 90 days, for example 1 Sep – 29 Nov 2026.
Volume target: about 7M AWS rows and 3M Azure rows, roughly 10M total.
Business units (as the team tag): Platform, Payments, Search, ML.
Product tiers (as the tier tag): free, premium, enterprise.
Environments: prod, staging, dev.
Accounts: 3–4 AWS accounts and 2 Azure subscriptions.
Planted anomaly: on a chosen date such as Day 60, one RDS instance and its compute cost jump about 40%. DAU stays flat, so cost per premium user rises. This is your demo story.
Untagged share: keep about 10% of costs untagged. Real billing data has this too, and it lets you show an "Unallocated" node in the Sankey.