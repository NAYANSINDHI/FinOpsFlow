# Benchmark results

- Date: 2026-12-15
- Rows: 10,001,649 FOCUS rows (AWS hourly + Azure daily)
- Engine: DuckDB 2.0.1, table loaded in date order
- Machine: Windows-11-10.0.26300-SP0, 12 logical CPUs
- Load time (Parquet -> table, with derived columns): 47.7s
- Method: 1 warm-up run + 5 timed runs, median reported

| Query | Median (ms) | Best (ms) | Result rows | < 1000 ms |
|---|---:|---:|---:|:---:|
| **Monthly EffectiveCost (review target)** | 26.3 | 24.6 | 3 | yes |
| Daily cost by service category | 55.2 | 54.4 | 453 | yes |
| Cost by team / tier / env (usage only) | 106.4 | 102.7 | 13 | yes |
| Top 10 resources in October | 46.6 | 40.6 | 10 | yes |
| Premium-tier daily cost (anomaly view) | 28.9 | 26.0 | 90 | yes |
| Single day drill-down | 10.7 | 8.6 | 8 | yes |
| List vs effective by provider | 107.8 | 94.9 | 4 | yes |
| Distinct resources | 70.0 | 66.9 | 1 | yes |
