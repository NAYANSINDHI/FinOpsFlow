# FinOpsFlow

FinOpsFlow normalizes AWS CUR and Azure cost exports into the FOCUS 1.0 format,
loads them into DuckDB, transforms them with dbt, and provides both Streamlit and
Apache Superset analytics.

## Features

- AWS CUR and Azure mock billing ingestion
- FOCUS 1.0 mapping and schema validation
- Partitioned Parquet processing for large datasets
- AWS/Azure normalization audit
- DuckDB analytical warehouse
- dbt staging and dimensional models
- Streamlit dashboard
- Apache Superset integration
- 10M-row benchmark tooling

## Project structure

```text
data/
  raw/                    Source billing and telemetry datasets
    telemetry/             Daily active users and API calls by tier
  focus/                  Normalized FOCUS Parquet files
  scale/                  Large partitioned dataset
dbt/                      dbt models and tests
docs/                     Mapping and benchmark documentation
focus/                    AWS/Azure FOCUS mappers and validation
generators/               Sample and scale dataset generators
scripts/                  Warehouse, audit, and benchmark tools
superset/                 Apache Superset container configuration
tests/                    Pytest suite
app.py                    Streamlit dashboard
```

## Prerequisites

- Python 3.11 or 3.12
- `pip` and `venv`
- Docker Desktop (only for Apache Superset)

## Local setup

Run all commands from the repository root.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 1. Generate the sample data

```powershell
python -m generators.generate_sample
python -m focus.pipeline
python scripts/setup_warehouse.py
```

The warehouse is created at `warehouse/finops.duckdb`.

### 2. Run dbt

```powershell
cd dbt
dbt build --profiles-dir .
cd ..
```

dbt writes staging and mart tables to `warehouse/finops_dbt.duckdb`.
The daily active users source is read from
`data/raw/telemetry/daily_active_users.csv` using the `dau_path` dbt variable and
normalized in the `stg_dau` staging model to one row per date and tier.
The `fct_daily_shared_cost_allocation` mart allocates shared Compute and
Databases usage costs to tiers in proportion to daily active users. If a day has
no active users, the full amount is retained as unallocated instead of being
divided by zero or dropped.
For dashboard queries, dbt publishes `vw_daily_unit_economics` at date-and-tier
grain and `vw_monthly_unit_economics` at month-and-tier grain. The monthly view
reports active-user-days and cost per active-user-day.

### 3. Run the Streamlit dashboard

```powershell
streamlit run app.py
```

After building the dbt models, open the URL printed by Streamlit, normally
`http://localhost:8501`. The unit economics dashboard reads
`vw_daily_unit_economics` and `vw_monthly_unit_economics` from
`warehouse/finops_dbt.duckdb`. It includes date and tier filters, active-user
and cost KPIs, daily cost-per-user and service cost charts, and a monthly
breakdown.

### 4. Detect resource spend anomalies

After building dbt, scan daily usage spend for one exact FOCUS resource ID:

```powershell
python -m anomaly.detect_spend --resource-id "i-0a123456789"
```

The detector reads `stg_focus` from `warehouse/finops_dbt.duckdb`, requires at
least 14 calendar days, fills days without usage with zero spend, and uses a
deterministic Isolation Forest with a default contamination of 5%. Configure the
expected anomaly fraction with `--contamination` (greater than 0 and less than
0.5). The command prints detected dates, costs, and anomaly scores; lower scores
are more anomalous. It reports a clear error when the resource has no data or
the available history is too short. To send an alert for each detected day,
provide `--webhook-url` or set `FINOPSFLOW_ALERT_WEBHOOK_URL`; without either,
the detector runs without sending notifications. Webhook HTTP or connection
failures exit with an error rather than being silently ignored.

```powershell
$env:FINOPSFLOW_ALERT_WEBHOOK_URL = "https://your-webhook-endpoint"
python -m anomaly.detect_spend --resource-id "i-0a123456789"
```

### 5. Run the normalization audit

```powershell
python scripts/normalization_audit.py
```

This verifies AWS/Azure schema parity and demonstrates a directly comparable
FOCUS workload.

## Scale dataset

Generate and normalize roughly 10M rows:

```powershell
python -m generators.generate_scale --target-rows 10000000 --days 90
python -m focus.pipeline_scale
python scripts/benchmark.py --runs 5 --threshold-ms 1000
```

The benchmark output is saved to [docs/benchmark_results.md](docs/benchmark_results.md).

## Apache Superset

Superset uses the same DuckDB warehouse as the rest of the project.
Create its local environment file and replace both placeholder secrets with
long random values. Keep the PostgreSQL password identical in
`POSTGRES_PASSWORD` and `SQLALCHEMY_DATABASE_URI`.

```powershell
Copy-Item superset\.env.example superset\.env
docker compose up -d --build
docker compose exec superset superset fab create-admin `
  --username admin --firstname FinOps --lastname Admin `
  --email admin@finopsflow.local --password "<choose-a-strong-password>"
```

Open `http://localhost:8088` and sign in with the admin credentials you created.

### Configure the DuckDB connection and dashboard

1. Open **Settings > Database Connections > + Database > Other**.
2. Set the SQLAlchemy URI:

   ```text
   duckdb:////app/finopsflow/warehouse/finops.duckdb
   ```

3. Test and save the connection as **FinOpsFlow DuckDB**.
4. Under **Data > Datasets**, add `monthly_provider_cost`,
   `daily_provider_cost`, and `daily_resource_cost` from the `main` schema.
5. Create charts from those datasets and add them to a dashboard named
   **FinOpsFlow Cost Overview**. Suggested charts: monthly effective cost by
   provider, daily cost trend by provider, and top resources by effective cost.

To chart the dbt unit-economics views, add a second DuckDB connection pointing to
`duckdb:////app/finopsflow/warehouse/finops_dbt.duckdb`, then add
`vw_daily_unit_economics` and `vw_monthly_unit_economics` from its `main` schema.
Use the daily view for daily active users, allocated shared cost, and cost per
active user; use the monthly view for active-user-days and cost per
active-user-day.

For a complete Superset scaffold with chart definitions, dataset fields, filters,
and SQL examples, see [docs/superset_unit_economics.md](docs/superset_unit_economics.md).

Useful example SQL:

```sql
SELECT billing_month,
       ProviderName,
       SUM(effective_cost) AS effective_cost
FROM monthly_provider_cost
GROUP BY 1, 2
ORDER BY 1, 2;
```

Stop Superset:

```powershell
docker compose down
```

## Tests

Set `PYTHONPATH` explicitly on Windows before running pytest:

```powershell
$env:PYTHONPATH = "."
pytest -q
```

dbt validation:

```powershell
cd dbt
dbt build --profiles-dir .
```

## Current benchmark

The recorded benchmark processes 10,001,649 FOCUS rows. The monthly
`SUM(EffectiveCost)` query completes in 19 ms on the benchmark machine, below
the required 1,000 ms target.
