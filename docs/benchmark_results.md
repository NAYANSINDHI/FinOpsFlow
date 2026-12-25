# Benchmark results

- Date: 2026-12-25
- Rows: 10,001,649 FOCUS rows (AWS hourly + Azure daily)
- Engine: DuckDB 2.0.1, table loaded in date order
- Machine: Windows-11-10.0.26300-SP0, 12 logical CPUs
- Load time (Parquet -> table, with derived columns): 84.5s
- Method: 1 warm-up run + 3 timed runs, median reported

| Query | Median (ms) | Best (ms) | Result rows | < 1000 ms |
|---|---:|---:|---:|:---:|
| **Monthly EffectiveCost (review target)** | 19.5 | 17.8 | 3 | yes |
| Daily cost by service category | 48.1 | 47.7 | 453 | yes |
| Cost by team / tier / env (usage only) | 82.3 | 82.1 | 13 | yes |
| Top 10 resources in October | 35.3 | 33.2 | 10 | yes |
| Premium-tier daily cost (anomaly view) | 24.0 | 23.6 | 90 | yes |
| Single day drill-down | 6.5 | 6.3 | 8 | yes |
| List vs effective by provider | 96.3 | 78.2 | 4 | yes |
| Distinct resources | 55.6 | 54.4 | 1 | yes |
