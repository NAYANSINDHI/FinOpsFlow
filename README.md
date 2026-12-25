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

### 3. Run the Streamlit dashboard

```powershell
streamlit run app.py
```

Open the URL printed by Streamlit, normally `http://localhost:8501`.

### 4. Run the normalization audit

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

```powershell
docker compose up -d --build
docker compose exec superset superset init
docker compose exec superset superset fab create-admin `
  --username admin --firstname Admin --lastname User `
  --email admin@finopsflow.local --password admin
```

Open `http://localhost:8088` and sign in with `admin` / `admin`.

The first startup must create the database connection:

1. Open **Settings > Database Connections**.
2. Choose **+ Database**.
3. Select **Other**.
4. Use this SQLAlchemy URI:

   ```text
   duckdb:////app/finopsflow/warehouse/finops.duckdb
   ```

5. Test and save the connection.
6. Import or create charts using the `focus_all`, `focus_usage`,
   `daily_provider_cost`, `monthly_provider_cost`, and `daily_resource_cost`
   views.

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
