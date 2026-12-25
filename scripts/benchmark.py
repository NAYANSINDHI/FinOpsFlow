"""
Load the FOCUS-normalized scale dataset into DuckDB and benchmark analytical queries.

Target (mid-project review): SUM(EffectiveCost) grouped by month over ~10M rows in < 1 second.

    python scripts/benchmark.py
    python scripts/benchmark.py --runs 7 --threshold-ms 1000

Writes docs/benchmark_results.md so the numbers are ready for your report.
"""
import argparse
import datetime as dt
import os
import platform
import shutil
import statistics
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]

QUERIES = [
    ("Monthly EffectiveCost (review target)", True,
     "SELECT usage_month, SUM(EffectiveCost) AS cost FROM focus_all GROUP BY 1 ORDER BY 1"),
    ("Daily cost by service category", False,
     "SELECT usage_date, ServiceCategory, SUM(EffectiveCost) AS cost FROM focus_all GROUP BY 1, 2"),
    ("Cost by team / tier / env (usage only)", False,
     "SELECT team, tier, env, SUM(EffectiveCost) AS cost FROM focus_all "
     "WHERE ChargeCategory = 'Usage' GROUP BY 1, 2, 3 ORDER BY cost DESC"),
    ("Top 10 resources in October", False,
     "SELECT ResourceId, SUM(EffectiveCost) AS cost FROM focus_all "
     "WHERE usage_date BETWEEN DATE '2026-10-01' AND DATE '2026-10-31' "
     "GROUP BY 1 ORDER BY cost DESC LIMIT 10"),
    ("Premium-tier daily cost (anomaly view)", False,
     "SELECT usage_date, SUM(EffectiveCost) AS cost FROM focus_all "
     "WHERE tier = 'premium' AND ChargeCategory = 'Usage' GROUP BY 1 ORDER BY 1"),
    ("Single day drill-down", False,
     "SELECT ServiceCategory, ProviderName, COUNT(*) AS rows, SUM(EffectiveCost) AS cost FROM focus_all "
     "WHERE usage_date = DATE '2026-10-15' GROUP BY 1, 2"),
    ("List vs effective by provider", False,
     "SELECT ProviderName, PricingCategory, SUM(ListCost) AS list_cost, SUM(EffectiveCost) AS eff_cost "
     "FROM focus_all WHERE ChargeCategory = 'Usage' GROUP BY 1, 2"),
    ("Distinct resources", False, "SELECT COUNT(DISTINCT ResourceId) FROM focus_all"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--focus", default=str(ROOT / "data" / "scale" / "focus"))
    ap.add_argument("--db", default=str(ROOT / "warehouse" / "finops_scale.duckdb"))
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--threshold-ms", type=float, default=1000)
    a = ap.parse_args()

    Path(a.db).parent.mkdir(parents=True, exist_ok=True)
    for stale in (Path(a.db), Path(a.db + ".wal")):          # rebuilt from scratch every run
        stale.unlink(missing_ok=True)
    shutil.rmtree(a.db + ".tmp", ignore_errors=True)
    con = duckdb.connect(a.db)

    # ---- load: one partition file at a time (small memory), in date order (time-sorted table
    # lets date filters skip data). team/tier/env are derived once here instead of per query.
    files = sorted(Path(a.focus).rglob("*.parquet"), key=lambda f: (f.parent.name, f.parts[-3]))

    def select_sql(f: Path) -> str:
        return f"""
            SELECT *,
                   COALESCE(json_extract_string(Tags, '$.team'), 'Unallocated') AS team,
                   COALESCE(json_extract_string(Tags, '$.tier'), 'Unallocated') AS tier,
                   COALESCE(json_extract_string(Tags, '$.env'),  'Unallocated') AS env,
                   CAST(ChargePeriodStart AS DATE)                              AS usage_date,
                   CAST(date_trunc('month', ChargePeriodStart) AS DATE)         AS usage_month
            FROM read_parquet('{f.as_posix()}', hive_partitioning = false)"""

    t0 = time.perf_counter()
    con.execute("CREATE TABLE focus_all AS " + select_sql(files[0]))
    for f in files[1:]:
        con.execute("INSERT INTO focus_all " + select_sql(f))
    load_s = time.perf_counter() - t0
    n_rows = con.execute("SELECT COUNT(*) FROM focus_all").fetchone()[0]
    print(f"Loaded {n_rows:,} rows from {len(files)} files into DuckDB in {load_s:.1f}s -> {a.db}\n")

    # ---- benchmark
    results = []
    for name, required, sql in QUERIES:
        con.execute(sql).fetchall()                                  # warm-up
        times = []
        for _ in range(a.runs):
            t = time.perf_counter()
            rows = con.execute(sql).fetchall()
            times.append((time.perf_counter() - t) * 1000)
        med = statistics.median(times)
        results.append((name, required, med, min(times), len(rows)))
        status = "PASS" if med < a.threshold_ms else "SLOW"
        flag = "  <-- required target" if required else ""
        print(f"{status}  {med:8.1f} ms (best {min(times):7.1f})  {name}{flag}")

    target = next(r for r in results if r[1])
    ok = target[2] < a.threshold_ms
    print(f"\nReview target: monthly SUM(EffectiveCost) over {n_rows:,} rows = {target[2]:.0f} ms "
          f"-> {'PASS' if ok else 'FAIL'} (< {a.threshold_ms:.0f} ms)")

    # ---- save a report
    out = ROOT / "docs" / "benchmark_results.md"
    lines = [
        "# Benchmark results", "",
        f"- Date: {dt.date.today()}",
        f"- Rows: {n_rows:,} FOCUS rows (AWS hourly + Azure daily)",
        f"- Engine: DuckDB {duckdb.__version__}, table loaded in date order",
        f"- Machine: {platform.platform()}, {os.cpu_count()} logical CPUs",
        f"- Load time (Parquet -> table, with derived columns): {load_s:.1f}s",
        f"- Method: 1 warm-up run + {a.runs} timed runs, median reported", "",
        "| Query | Median (ms) | Best (ms) | Result rows | < {0:.0f} ms |".format(a.threshold_ms),
        "|---|---:|---:|---:|:---:|",
    ]
    for name, required, med, best, nrows in results:
        label = f"**{name}**" if required else name
        lines.append(f"| {label} | {med:.1f} | {best:.1f} | {nrows:,} | {'yes' if med < a.threshold_ms else 'no'} |")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
