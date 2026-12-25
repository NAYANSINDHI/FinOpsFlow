import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

from focus import pipeline_scale
from focus.aws_mapper import REQUIRED_RAW_COLUMNS as AWS_REQUIRED
from focus.azure_mapper import REQUIRED_RAW_COLUMNS as AZ_REQUIRED
from focus.schema import FOCUS_SCHEMA
from generators.generate_scale import generate


def read_file(path):
    """Read one Parquet file as-is (pq.read_table would add a 'date' column from date=... folders)."""
    return pq.ParquetFile(path).read()


@pytest.fixture(scope="module")
def raw_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("scale") / "raw"
    stats = generate(target_rows=30_000, days=6, out=out, seed=7, verbose=False)
    return out, stats


def test_row_count_close_to_target(raw_dir):
    _, stats = raw_dir
    assert 29_000 <= stats["total"] <= 31_000
    assert stats["aws"] > stats["azure"]


def test_one_partition_per_day_plus_adjustments(raw_dir):
    out, _ = raw_dir
    assert len(list((out / "aws").glob("date=*"))) == 6
    assert len(list((out / "azure").glob("date=*"))) == 6
    assert (out / "aws" / "adjustments" / "part.parquet").exists()
    assert (out / "telemetry" / "daily_active_users.parquet").exists()


def test_raw_schemas_have_columns_the_mappers_need(raw_dir):
    out, _ = raw_dir
    aws = read_file(next((out / "aws").glob("date=*/part.parquet")))
    az = read_file(next((out / "azure").glob("date=*/part.parquet")))
    assert set(AWS_REQUIRED) <= set(aws.column_names)
    assert set(AZ_REQUIRED) <= set(az.column_names)


def test_aws_is_hourly_and_azure_is_daily(raw_dir):
    out, _ = raw_dir
    aws = read_file(next((out / "aws").glob("date=*/part.parquet")))
    hours = pc.subtract(aws["line_item_usage_end_date"], aws["line_item_usage_start_date"])
    assert set(hours.cast("int64").to_pylist()) == {3_600_000_000}        # 1 hour in microseconds
    az = read_file(next((out / "azure").glob("date=*/part.parquet")))
    assert len(pc.unique(az["Date"])) == 1                                  # one date per partition


def test_generation_is_reproducible(tmp_path):
    a = generate(10_000, 3, tmp_path / "a", seed=1, verbose=False)
    b = generate(10_000, 3, tmp_path / "b", seed=1, verbose=False)
    ta = read_file(next((tmp_path / "a" / "aws").glob("date=*/part.parquet")))
    tb = read_file(next((tmp_path / "b" / "aws").glob("date=*/part.parquet")))
    assert a["total"] == b["total"]
    assert ta.equals(tb)


def test_chunked_pipeline_normalizes_and_reconciles_everything(raw_dir, tmp_path):
    out, stats = raw_dir
    result = pipeline_scale.run(out, tmp_path / "focus", verbose=False)
    assert result["rows"] == stats["total"]                  # no rows lost or duplicated
    assert result["aws"]["files"] == 7                       # 6 days + adjustments
    sample = read_file(next((tmp_path / "focus" / "aws").glob("date=*/part.parquet")))
    assert sample.schema.equals(FOCUS_SCHEMA)


def test_anomaly_raises_payments_prod_cost(tmp_path):
    out = tmp_path / "raw"
    generate(target_rows=40_000, days=6, out=out, seed=3, verbose=False)   # anomaly day = index 4
    tags_cost = {}
    for day in range(6):
        t = read_file(out / "aws" / f"date=2026-09-0{day + 1}" / "part.parquet").to_pandas()
        t = t[t["resource_tags"].str.contains('"user_team": "Payments"') &
              t["resource_tags"].str.contains('"user_env": "prod"') &
              t["product_servicecode"].isin(["AmazonEC2", "AmazonRDS"])]
        tags_cost[day] = t["line_item_unblended_cost"].sum()
    before, after = tags_cost[3], tags_cost[4]
    assert after / before == pytest.approx(1.4, rel=0.05)
