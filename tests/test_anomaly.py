import sys
from unittest.mock import Mock

import duckdb
import pandas as pd
import pytest
import requests

import anomaly.detect_spend as anomaly_detector
from anomaly.detect_spend import detect_daily_anomalies, load_daily_spend
from anomaly.detect_spend import send_webhook_alert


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


def test_webhook_posts_anomaly_details(monkeypatch):
    response = Mock()
    post = Mock(return_value=response)
    monkeypatch.setattr(anomaly_detector.requests, "post", post)
    anomaly = pd.Series({
        "usage_date": pd.Timestamp("2026-10-30"),
        "daily_cost": 200.0,
        "anomaly_score": -0.8,
    })

    send_webhook_alert("https://example.test/hook", "resource-1", anomaly)

    post.assert_called_once_with(
        "https://example.test/hook",
        json={
            "text": "Cloud spend anomaly for resource resource-1 on 2026-10-30: $200.00",
            "resource_id": "resource-1",
            "usage_date": "2026-10-30",
            "daily_cost": 200.0,
            "anomaly_score": -0.8,
        },
        timeout=10,
    )
    response.raise_for_status.assert_called_once_with()


def test_webhook_http_errors_are_not_suppressed(monkeypatch):
    response = Mock()
    response.raise_for_status.side_effect = requests.HTTPError("HTTP 500")
    monkeypatch.setattr(anomaly_detector.requests, "post", Mock(return_value=response))
    anomaly = pd.Series({
        "usage_date": pd.Timestamp("2026-10-30"),
        "daily_cost": 200.0,
        "anomaly_score": -0.8,
    })

    with pytest.raises(requests.HTTPError, match="HTTP 500"):
        send_webhook_alert("https://example.test/hook", "resource-1", anomaly)


def test_cli_uses_webhook_environment_variable(monkeypatch):
    response = Mock()
    post = Mock(return_value=response)
    monkeypatch.setattr(anomaly_detector.requests, "post", post)
    monkeypatch.setattr(
        anomaly_detector,
        "load_daily_spend",
        lambda _db_path, _resource_id: pd.DataFrame({
            "usage_date": pd.date_range("2026-10-01", periods=30),
            "daily_cost": [10.0] * 29 + [200.0],
        }),
    )
    monkeypatch.setenv("FINOPSFLOW_ALERT_WEBHOOK_URL", "https://example.test/hook")
    monkeypatch.setattr(sys, "argv", ["detect_spend", "--resource-id", "resource-1"])

    anomaly_detector.main()

    post.assert_called_once()
    assert post.call_args.kwargs["timeout"] == 10
    assert post.call_args.kwargs["json"]["resource_id"] == "resource-1"


def test_cli_reports_webhook_delivery_errors_without_leaking_url(monkeypatch, capsys):
    webhook_url = "https://example.test/hook?secret=not-for-logs"
    monkeypatch.setattr(
        anomaly_detector.requests,
        "post",
        Mock(side_effect=requests.ConnectionError("connection failed")),
    )
    monkeypatch.setattr(
        anomaly_detector,
        "load_daily_spend",
        lambda _db_path, _resource_id: pd.DataFrame({
            "usage_date": pd.date_range("2026-10-01", periods=30),
            "daily_cost": [10.0] * 29 + [200.0],
        }),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "detect_spend",
            "--resource-id",
            "resource-1",
            "--webhook-url",
            webhook_url,
        ],
    )

    with pytest.raises(SystemExit) as error:
        anomaly_detector.main()

    assert error.value.code == 2
    stderr = capsys.readouterr().err
    assert "Webhook delivery failed: ConnectionError" in stderr
    assert webhook_url not in stderr
