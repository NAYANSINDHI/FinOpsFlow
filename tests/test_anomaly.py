import duckdb
import pandas as pd
import pytest

from anomaly.detect_spend import detect_daily_anomalies, load_daily_spend


def test_load_daily_spend_filters_exact_resource_and_usage(tmp_path):
    db_path = tmp_path / "costs.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute("""
        create table stg_focus (
            usage_date date,
            resource_id varchar,
            is_usage boolean,
            effective_cost double
        )
    """)
    con.executemany(
        "insert into stg_focus values (?, ?, ?, ?)",
        [
            ("2026-10-01", "resource-1", True, 4.0),
            ("2026-10-01", "resource-1", True, 6.0),
            ("2026-10-01", "resource-10", True, 100.0),
            ("2026-10-02", "resource-1", False, 200.0),
        ],
    )
    con.close()

    result = load_daily_spend(db_path, "resource-1")

    assert result.to_dict("records") == [
        {"usage_date": pd.Timestamp("2026-10-01"), "daily_cost": 10.0}
    ]


def test_isolation_forest_flags_unexpected_spend_spike():
    spend = pd.DataFrame({
        "usage_date": pd.date_range("2026-10-01", periods=30),
        "daily_cost": [10.0] * 29 + [200.0],
    })

    results = detect_daily_anomalies(spend)

    anomalies = results.loc[results["is_anomaly"]]
    assert anomalies["usage_date"].dt.date.tolist() == [
        pd.Timestamp("2026-10-30").date()
    ]
    assert anomalies.iloc[0]["anomaly_score"] < results.loc[
        ~results["is_anomaly"], "anomaly_score"
    ].min()


@pytest.mark.parametrize(
    ("spend", "kwargs", "message"),
    [
        (None, {}, "daily_spend must be a pandas DataFrame"),
        (pd.DataFrame(), {}, "missing required columns"),
        (
            pd.DataFrame({
                "usage_date": pd.date_range("2026-10-01", periods=2),
                "daily_cost": [-1.0, 2.0],
            }),
            {},
            "finite and non-negative",
        ),
        (
            pd.DataFrame({
                "usage_date": pd.date_range("2026-10-01", periods=3),
                "daily_cost": [1.0, 2.0, 3.0],
            }),
            {},
            "At least 14 calendar days",
        ),
        (
            pd.DataFrame({
                "usage_date": pd.date_range("2026-10-01", periods=14),
                "daily_cost": [1.0] * 14,
            }),
            {"contamination": 0.5},
            "contamination must be greater",
        ),
    ],
)
def test_anomaly_detection_validates_inputs(spend, kwargs, message):
    with pytest.raises(ValueError, match=message):
        detect_daily_anomalies(spend, **kwargs)


def test_anomaly_detection_fills_missing_calendar_days_with_zero():
    spend = pd.DataFrame({
        "usage_date": pd.to_datetime(["2026-10-01", "2026-10-15"]),
        "daily_cost": [10.0, 10.0],
    })

    results = detect_daily_anomalies(spend)

    assert len(results) == 15
    assert results.loc[1, "daily_cost"] == 0.0
