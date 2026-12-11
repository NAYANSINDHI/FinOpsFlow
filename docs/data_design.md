# Data Design — FinOpsFlow Synthetic Datasets

All data in this project is synthetic, produced by `generators/generate_sample.py`.
Real billing data is confidential, so the generator imitates the structure of AWS CUR 2.0
and Azure cost exports and plants known patterns that the pipeline must detect.

The generator uses a fixed random seed (42), so every run produces identical data.
Raw files are not committed to git; run the generator to recreate them.

## 1. Time range

| Setting | Value |
|---|---|
| Start date | 2026-09-01 |
| Length | 90 days (to 2026-11-29) |
| Grain | one row per resource per day |
| Billing periods | September, October, November 2026 |

## 2. Output datasets

| Dataset | Path | Rows | Format |
|---|---|---|---|
| AWS CUR sample | `data/raw/aws/aws_cur_sample` | 1,182 (1,170 usage + 9 tax + 3 credit) | CSV + Parquet |
| Azure cost sample | `data/raw/azure/azure_cost_sample` | 810 | CSV + Parquet |
| Daily active users | `data/raw/telemetry/daily_active_users` | 270 (90 days × 3 tiers) | CSV + Parquet |

Total billing rows: 1,992. A later scale-up (Day 4) increases resources and days to reach
roughly 10 million rows for the performance check.

## 3. Accounts

| Provider | Role | ID |
|---|---|---|
| AWS | Payer (billing) account | 111111111111 |
| AWS | Production | 222222222222 |
| AWS | Staging | 333333333333 |
| AWS | Development | 444444444444 |
| Azure | Billing account | 86115370 |
| Azure | Production subscription | a1b2c3d4-0000-4000-8000-000000000001 |
| Azure | Development subscription | a1b2c3d4-0000-4000-8000-000000000002 |

## 4. Business dimensions (tags)

Every tagged resource carries three tags:

| Tag | Values | Purpose |
|---|---|---|
| team | Payments, Search, ML, Platform | Business unit (Sankey level) |
| env | prod, staging, dev | Environment |
| tier | premium, free, enterprise, shared | Which customer tier the resource serves |

`tier = shared` marks common infrastructure (shared database, CDN, storage, app service).
Its cost is split across tiers in the unit economics step.

Two resources are deliberately **untagged** (AWS DynamoDB `search-index` table, AWS dev NAT
gateway, and the Azure `dev-box` VM — three resources in total across both clouds), about
10% of spend. Real billing data always has untagged cost, and the dashboard shows it as an
"Unallocated" node.

## 5. Resource inventory

### AWS (13 resources)

| Resource | Service | Team / Tier | Pricing behaviour |
|---|---|---|---|
| i-0a1payments01 (m5.xlarge) | EC2 | Payments / premium | 24 h/day, Savings Plan covered, **anomaly** |
| i-0b2search01 (c5.2xlarge) | EC2 | Search / free | 24 h/day, Savings Plan covered |
| i-0c3mltrain01 (g4dn.xlarge) | EC2 | ML / enterprise | 6–20 h/day (training jobs) |
| i-0d4bastion01 (t3.medium) | EC2 | Platform / shared | 24 h/day |
| i-0e5stagingapp (m5.large) | EC2 | Platform / shared (staging) | 24 h/day |
| payments-db (db.r5.large) | RDS | Payments / premium | 24 h/day, **anomaly** |
| shared-db (db.m5.large) | RDS | Platform / shared | 24 h/day |
| finops-app-assets | S3 | Platform / shared | 5,000 GB, growing 0.3%/day |
| finops-ml-datasets | S3 | ML / enterprise | 12,000 GB, growing 0.3%/day |
| notify function | Lambda | Payments / premium | follows user traffic |
| CDN distribution | CloudFront | Platform / shared | follows user traffic |
| search-index table | DynamoDB | untagged | follows user traffic |
| dev NAT gateway | EC2 (NAT) | untagged (dev) | 24 h/day |

Plus per month: one 18% GST **Tax** line per usage account, and one −50 USD promotional
**Credit** on the production account.

### Azure (9 resources)

| Resource | Service | Team / Tier | Pricing behaviour |
|---|---|---|---|
| payments-worker (D4s v5) | Virtual Machines | Payments / premium | 24 h/day, Reservation (40% off PAYG) |
| search-indexer (D8s v5) | Virtual Machines | Search / free | 24 h/day |
| ml-gpu-01 (NC6s v3) | Virtual Machines | ML / enterprise | 2–8 h/day |
| dev-box (B2s) | Virtual Machines | untagged (dev) | 24 h/day |
| shared-db | SQL Database | Platform / shared | 24 h/day |
| payments-db | SQL Database | Payments / premium | 24 h/day |
| stfinopsassets | Storage (Hot) | Platform / shared | 8,000 GB, growing |
| stmlarchive | Storage (Archive) | ML / enterprise | 20,000 GB, growing |
| asp-frontend (P1 v3) | App Service | Platform / shared | 24 h/day |

## 6. Traffic model

User-driven usage (Lambda, CloudFront, DynamoDB, and DAU itself) follows:

- steady growth of 0.2% per day,
- weekends at 80% of weekday traffic,
- small random noise (±2–5%).

## 7. Telemetry (Daily Active Users)

| Tier | Base DAU | API calls per user per day |
|---|---|---|
| free | 12,000 | 40 |
| premium | 2,500 | 180 |
| enterprise | 300 | 900 |

DAU follows the same traffic model as above, so cost and users move together under normal
conditions.

## 8. Planted anomaly (demo story)

| Setting | Value |
|---|---|
| Start date | 2026-10-31 (day 60) |
| Affected resources | AWS payments-db (RDS) and AWS i-0a1payments01 (EC2) |
| Effect | unit rate × 1.40 (simulates a bad deployment that resized the instances) |
| DAU | unchanged |

Expected results the pipeline must reproduce:

- payments-db daily cost rises from about 6.0 to about 8.4 USD.
- Cost per premium user rises noticeably from 31 Oct while premium DAU stays flat.
- The Isolation Forest (Week 4) flags both resources from 31 Oct onwards.

## 9. Assumptions and simplifications

- All costs are in USD.
- Savings Plan effective cost = 72% of on-demand; Azure reservation price = 60% of PAYG.
- No Savings Plan fee/negation rows and no reservation purchase rows (see
  `focus_mapping.md`, rule 3.3).
- Prices are close to real public list prices but are not guaranteed to be current.
