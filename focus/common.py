"""Helpers shared by every provider mapper (AWS, Azure, ...)."""
import csv
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
LOOKUP_PATH = ROOT / "focus" / "service_category.csv"

NULL_STR = pa.scalar(None, pa.string())
NULL_F64 = pa.scalar(None, pa.float64())


def map_column(col: pa.Array, mapping: dict, name: str) -> pa.Array:
    """Dictionary lookup. NULL input -> NULL output. Unknown non-null value -> error."""
    keys = pa.array(list(mapping.keys()), pa.string())
    vals = pa.array(list(mapping.values()), pa.string())
    idx = pc.index_in(col, value_set=keys)
    unmapped = pc.and_(pc.is_valid(col), pc.is_null(idx))
    if pc.any(unmapped).as_py():
        bad = pc.unique(pc.filter(col, unmapped)).to_pylist()
        raise ValueError(f"Unmapped values in {name}: {bad}")
    return pc.take(vals, idx)


def empty_to_null(col: pa.Array) -> pa.Array:
    return pc.if_else(pc.equal(col, ""), NULL_STR, col)


def normalize_tags(col: pa.Array) -> pa.Array:
    """Canonical tag JSON: compact, keys sorted. NULL or empty string -> '{}' (untagged).

    Providers format the same tags differently (spacing, key order), which would break
    GROUP BY / equality on Tags. Tag strings have very few distinct values, so we
    canonicalize each distinct value once in Python and map the whole column vectorized.
    Invalid JSON raises ValueError.
    """
    mapping = {}
    for v in pc.unique(col).to_pylist():
        if v is None or v == "":
            continue
        mapping[v] = json.dumps(json.loads(v), sort_keys=True, separators=(",", ":"))
    keys = pa.array(list(mapping.keys()), pa.string())
    vals = pa.array(list(mapping.values()), pa.string())
    result = pc.take(vals, pc.index_in(col, value_set=keys))
    return pc.fill_null(result, "{}")


def load_service_lookup(provider: str) -> dict:
    """service_code -> (service_name, service_category) for one provider."""
    with open(LOOKUP_PATH, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["provider"] == provider]
    return {r["service_code"]: (r["service_name"], r["service_category"]) for r in rows}


def billing_period(charge_start: pa.Array):
    """Return (BillingPeriodStart, BillingPeriodEnd) arrays for a timestamp column."""
    start = pc.floor_temporal(charge_start, unit="month")
    # month start + 32 days always lands inside the next month -> floor again = next month start
    end = pc.floor_temporal(
        pc.add(start, pa.scalar(32 * 86400 * 1_000_000, pa.duration("us"))), unit="month"
    )
    return start, end


def read_raw(input_dir: Path) -> pa.Table:
    files = sorted(Path(input_dir).glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"No .parquet files in {input_dir}")
    return pa.concat_tables([pq.read_table(p) for p in files])
