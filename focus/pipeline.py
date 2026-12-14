"""
Run both mappers and write one unified FOCUS dataset.

    python -m focus.pipeline

Outputs (data/focus/):
    aws_focus.parquet, azure_focus.parquet, focus_all.parquet
"""
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from focus.aws_mapper import normalize_aws, reconcile as reconcile_aws
from focus.azure_mapper import normalize_azure, reconcile as reconcile_azure
from focus.common import ROOT, read_raw
from focus.schema import FOCUS_SCHEMA


def run() -> pa.Table:
    out_dir = ROOT / "data" / "focus"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("== AWS ==")
    raw_aws = read_raw(ROOT / "data" / "raw" / "aws")
    aws = normalize_aws(raw_aws)
    reconcile_aws(raw_aws, aws)

    print("== Azure ==")
    raw_azure = read_raw(ROOT / "data" / "raw" / "azure")
    azure = normalize_azure(raw_azure)
    reconcile_azure(raw_azure, azure)

    # identical schema is the whole point of FOCUS
    assert aws.schema.equals(FOCUS_SCHEMA) and azure.schema.equals(FOCUS_SCHEMA)
    unified = pa.concat_tables([aws, azure])

    pq.write_table(aws, out_dir / "aws_focus.parquet")
    pq.write_table(azure, out_dir / "azure_focus.parquet")
    pq.write_table(unified, out_dir / "focus_all.parquet")

    print("== Unified ==")
    print(f"{unified.num_rows:,} rows, {unified.num_columns} columns, "
          f"BilledCost total = {pc.sum(unified['BilledCost']).as_py():,.2f} USD")
    return unified


if __name__ == "__main__":
    run()
