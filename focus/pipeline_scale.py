"""
Normalize a large, partitioned raw dataset to FOCUS, one partition file at a time.

Memory stays small because only one day of data is ever loaded. Every partition is
reconciled (row count + total cost) before it is written.

    python -m focus.pipeline_scale
    python -m focus.pipeline_scale --raw data/scale/raw --out data/scale/focus

Output mirrors the raw layout:
    data/scale/focus/aws/date=2026-09-01/part.parquet ...
    data/scale/focus/azure/date=2026-09-01/part.parquet ...
"""
import argparse
import time
from pathlib import Path

import pyarrow.parquet as pq

from focus.aws_mapper import normalize_aws, reconcile as reconcile_aws
from focus.azure_mapper import normalize_azure, reconcile as reconcile_azure
from focus.common import ROOT

PROVIDERS = {
    "aws": (normalize_aws, reconcile_aws),
    "azure": (normalize_azure, reconcile_azure),
}


def normalize_partitions(provider: str, raw_dir: Path, out_dir: Path) -> dict:
    normalize, reconcile = PROVIDERS[provider]
    files = sorted((raw_dir / provider).rglob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"No parquet files under {raw_dir / provider}")
    rows, total = 0, 0.0
    for f in files:
        raw = pq.ParquetFile(f).read()      # ParquetFile: never adds hive 'date' column
        out = normalize(raw)
        total += reconcile(raw, out, verbose=False)      # raises on any mismatch
        dest = out_dir / provider / f.relative_to(raw_dir / provider)
        dest.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(out, dest, compression="snappy")
        rows += out.num_rows
    return {"files": len(files), "rows": rows, "billed_cost": total}


def run(raw_dir: Path = ROOT / "data" / "scale" / "raw",
        out_dir: Path = ROOT / "data" / "scale" / "focus", verbose: bool = True) -> dict:
    raw_dir, out_dir = Path(raw_dir), Path(out_dir)
    t0 = time.time()
    stats = {}
    for provider in PROVIDERS:
        stats[provider] = normalize_partitions(provider, raw_dir, out_dir)
        if verbose:
            s = stats[provider]
            print(f"{provider:>5}: {s['files']:>3} files, {s['rows']:>10,} rows, "
                  f"BilledCost {s['billed_cost']:>14,.2f} USD  (all partitions reconciled)")
    stats["seconds"] = time.time() - t0
    stats["rows"] = sum(stats[p]["rows"] for p in PROVIDERS)
    if verbose:
        print(f"Total {stats['rows']:,} rows normalized in {stats['seconds']:.0f}s -> {out_dir}")
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Chunked FOCUS normalization")
    ap.add_argument("--raw", default=str(ROOT / "data" / "scale" / "raw"))
    ap.add_argument("--out", default=str(ROOT / "data" / "scale" / "focus"))
    a = ap.parse_args()
    run(Path(a.raw), Path(a.out))
