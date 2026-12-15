# FinOpsFlow: Cloud Cost Intelligence & Unit Economics Engine

FinOpsFlow turns raw cloud billing data from multiple vendors into one standardized dataset
and answers the question dashboards usually can't: **"How much did it cost to serve one
premium user last Tuesday?"**

Enterprises spend millions on AWS, Azure and GCP, but their billing data sits in
proprietary formats. FinOpsFlow normalizes it to the open
[FOCUS 1.0](https://focus.finops.org) specification, joins it with application telemetry,
and reports cost per unit (cost per premium user, per 1K API calls) so a cost spike caused
by a software deployment becomes visible immediately.

## Architecture

```mermaid
flowchart LR
    A[Raw AWS CUR 2.0] --> N[FOCUS normalization engine<br/>Python + Apache Arrow]
    B[Raw Azure cost export] --> N
    N --> P[(Parquet: focus_all)]
    P --> D[(DuckDB OLAP)]
    T[App telemetry<br/>DAU, API calls] --> M
    D --> M[dbt models<br/>allocation + unit economics]
    M --> S[Superset dashboard<br/>Sankey, waterfall]
    M --> I[Isolation Forest<br/>anomaly detection] --> W[Webhook alert]
```

## Status

| Phase | Scope | Status |
|---|---|---|
| Week 1 | Repo, environment, synthetic AWS/Azure/telemetry data, 10M-row scale-up, DuckDB benchmark | Done |
| Week 2 | AWS and Azure to FOCUS mappers, validation, normalization audit, performance check | Mappers, audit and performance check done; validator and dbt models planned |
| Week 3 | Unit economics join (dbt), Superset dashboard | Planned |
| Week 4 | Anomaly detection, webhook alerts, Sankey and waterfall charts | Planned |

## Quick start

Requires Python 3.11.

```bash
git clone <your-repo-url>
cd FinOpsFlow
python -m venv .venv
.venv\Scripts\activate          # Windows;  source .venv/bin/activate on Linux/Mac
pip install -r requirements.txt

python generators/generate_sample.py     # 1) create synthetic raw data
python -m focus.pipeline                 # 2) normalize both clouds to FOCUS
python scripts/normalization_audit.py    # 3) prove AWS and Azure are comparable
python -m pytest tests -q                # 4) run the test suite (33 tests)
```

### Scale-up to ~10 million rows

```bash
python generators/generate_scale.py      # ~10M raw rows, one Parquet file per day (about 1 minute)
python -m focus.pipeline_scale           # normalize to FOCUS partition by partition, reconciling each
python scripts/benchmark.py              # load into DuckDB, time the queries, write docs/benchmark_results.md
```

Use `--target-rows 2000000` on the generator for a quicker, smaller run.

Use `python -m pytest` (not bare `pytest`) and run commands from the repo root.

## What it produces today

- **Synthetic data** (seeded, reproducible): 1,992 billing rows over 90 days
  (AWS CUR 2.0-style: 1,182 rows; Azure: 810 rows) plus daily active users and API calls
  per customer tier.
- **FOCUS normalization:** both clouds mapped into an identical 23-column FOCUS schema and
  merged into `data/focus/focus_all.parquet`.
- **Reconciliation:** every run checks that row counts and total cost after normalization
  match the raw files exactly.
- **10M-row dataset:** a fleet of thousands of resources, AWS hourly (like a real CUR) and Azure
  daily (like a real export), generated and normalized one day at a time so memory stays small.
- **Performance check:** `scripts/benchmark.py` times analytical queries in DuckDB. The mid-review
  target (`SUM(EffectiveCost)` by month over 10M rows in under 1 second) is checked automatically;
  results are saved in `docs/benchmark_results.md`.
- **Normalization audit:** the same workload (Payments VM, 24 hours) on AWS and Azure lands in
  the same schema with the same categories, units and tags. The audit also shows commitment
  savings: AWS Savings Plans 28%, Azure reservations 40%.

## Repository layout

```
finopsflow/
├── generators/      synthetic data: generate_sample.py (2K rows), generate_scale.py (10M rows)
├── focus/           FOCUS normalization engine
│   ├── schema.py            target FOCUS schema (23 columns)
│   ├── common.py            helpers shared by all mappers
│   ├── aws_mapper.py        AWS CUR 2.0 -> FOCUS
│   ├── azure_mapper.py      Azure cost export -> FOCUS
│   ├── pipeline.py          runs both mappers on the small dataset, writes the unified file
│   ├── pipeline_scale.py    chunked, per-partition normalization for the 10M-row dataset
│   └── service_category.csv ServiceName / ServiceCategory lookup
├── scripts/         normalization_audit.py, benchmark.py, exploration
├── tests/           pytest suite for both mappers
├── docs/            focus_mapping.md, data_design.md
├── anomaly/         Isolation Forest + webhook (planned)
├── dbt/             unit economics models (planned)
├── warehouse/       DuckDB file (not committed)
└── data/            raw and normalized Parquet (not committed)
```

## Design decisions

- **Vectorized Arrow, no row loops.** Mappers use `pyarrow.compute` on whole columns, so
  the same code scales to millions of rows.
- **Chunked processing.** Data is generated, normalized and reconciled one day-partition at a
  time, so a 10M-row run never holds more than one day in memory.
- **Strict normalization.** Unknown charge types, services, units or pricing models fail the
  run and name the offending values, so nothing is silently miscategorized.
- **Canonical tags.** Tags from every cloud are written as compact, key-sorted JSON so the
  same tags always group together.
- **Independent reconciliation.** Totals are re-computed through a different code path
  (pandas) than the mapper itself.
- **Synthetic data with a planted story.** From 31 Oct 2026 the Payments database and API
  cost 40% more while user counts stay flat, which is the "bad deployment" case the unit
  economics and anomaly detection must find.

## Documentation

- [`docs/focus_mapping.md`](docs/focus_mapping.md): column-by-column AWS and Azure to FOCUS rules,
  validation rules and the audit example.
- [`docs/data_design.md`](docs/data_design.md): accounts, resources, tags, traffic model and
  the planted anomaly in the synthetic datasets.

## Simplifications

- All costs in USD; sample data only, no real billing data.
- Savings Plan fee/negation rows and reservation purchase rows are not generated; commitment
  discounts appear directly in `EffectiveCost` (see `focus_mapping.md`, rule 3.3).
- Costs are stored as 64-bit floats; a production system would use decimals.

## Tech stack

Python, Apache Arrow (PyArrow), DuckDB, pytest. Planned: dbt (dbt-duckdb), scikit-learn
(Isolation Forest), Apache Superset.
