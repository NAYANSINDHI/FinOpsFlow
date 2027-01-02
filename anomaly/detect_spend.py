"""Detect daily cloud-resource spend anomalies with Isolation Forest."""
import argparse
import os
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests
from sklearn.ensemble import IsolationForest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "warehouse" / "finops_dbt.duckdb"
MINIMUM_DAYS = 14


def load_daily_spend(db_path: str | Path, resource_id: str) -> pd.DataFrame:
    """Load daily FOCUS usage spend for one exact resource ID."""
    if not isinstance(resource_id, str) or not resource_id.strip():
        raise ValueError("resource_id must not be empty")

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute(
            """
            select usage_date, sum(effective_cost) as daily_cost
            from stg_focus
            where resource_id = ? and is_usage
            group by usage_date
            order by usage_date
            """,
            [resource_id],
        ).df()
    finally:
        con.close()


def detect_daily_anomalies(
    daily_spend: pd.DataFrame,
    contamination: float = 0.05,
    minimum_days: int = MINIMUM_DAYS,
) -> pd.DataFrame:
    """Return daily spend with Isolation Forest anomaly labels and scores."""
    if not isinstance(daily_spend, pd.DataFrame):
        raise ValueError("daily_spend must be a pandas DataFrame")
    try:
        contamination = float(contamination)
    except (TypeError, ValueError) as exc:
        raise ValueError("contamination must be a number between 0 and 0.5") from exc
    if not np.isfinite(contamination) or not 0 < contamination < 0.5:
        raise ValueError("contamination must be greater than 0 and less than 0.5")
    if isinstance(minimum_days, bool) or not isinstance(minimum_days, (int, np.integer)):
        raise ValueError("minimum_days must be an integer of at least 2")
    if minimum_days < 2:
        raise ValueError("minimum_days must be at least 2")

    missing = {"usage_date", "daily_cost"} - set(daily_spend.columns)
    if missing:
        raise ValueError(f"daily_spend is missing required columns: {sorted(missing)}")
    if daily_spend.empty:
        raise ValueError("No daily spend rows were found for this resource")

    spend = daily_spend.loc[:, ["usage_date", "daily_cost"]].copy()
    spend["usage_date"] = pd.to_datetime(spend["usage_date"], errors="raise")
    if spend["usage_date"].isna().any():
        raise ValueError("usage_date values must not be null")
    spend["usage_date"] = spend["usage_date"].dt.normalize()
    spend["daily_cost"] = pd.to_numeric(spend["daily_cost"], errors="raise")
    values = spend["daily_cost"].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("daily_cost values must be finite and non-negative")

    spend = spend.groupby("usage_date", as_index=False)["daily_cost"].sum()
    spend = (
        spend.set_index("usage_date")
        .asfreq("D", fill_value=0)
        .rename_axis("usage_date")
        .reset_index()
    )
    if len(spend) < minimum_days:
        raise ValueError(
            f"At least {minimum_days} calendar days are required; found {len(spend)}"
        )
    if not np.isfinite(spend["daily_cost"].to_numpy(dtype=float)).all():
        raise ValueError("aggregated daily_cost values must be finite")

    model = IsolationForest(
        contamination=contamination,
        random_state=42,
        n_estimators=200,
    )
    costs = spend[["daily_cost"]]
    spend["is_anomaly"] = model.fit_predict(costs) == -1
    spend["anomaly_score"] = model.score_samples(costs)
    return spend


def send_webhook_alert(
    webhook_url: str,
    resource_id: str,
    anomaly: pd.Series,
) -> None:
    """Post one detected resource/day anomaly to a JSON webhook."""
    usage_date = pd.Timestamp(anomaly["usage_date"]).date().isoformat()
    daily_cost = float(anomaly["daily_cost"])
    payload = {
        "text": (
            f"Cloud spend anomaly for resource {resource_id} on {usage_date}: "
            f"${daily_cost:,.2f}"
        ),
        "resource_id": resource_id,
        "usage_date": usage_date,
        "daily_cost": daily_cost,
        "anomaly_score": float(anomaly["anomaly_score"]),
    }
    response = requests.post(webhook_url, json=payload, timeout=10)
    response.raise_for_status()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resource-id", required=True, help="Exact FOCUS ResourceId")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="dbt DuckDB path")
    parser.add_argument(
        "--contamination",
        type=float,
        default=0.05,
        help="Expected fraction of anomalous days (0 < value < 0.5)",
    )
    parser.add_argument(
        "--webhook-url",
        default=os.getenv("FINOPSFLOW_ALERT_WEBHOOK_URL"),
        help="Webhook URL; defaults to FINOPSFLOW_ALERT_WEBHOOK_URL",
    )
    args = parser.parse_args()

    try:
        spend = load_daily_spend(args.db, args.resource_id)
        results = detect_daily_anomalies(spend, contamination=args.contamination)
    except (OSError, duckdb.Error, ValueError) as exc:
        parser.error(str(exc))

    anomalies = results.loc[results["is_anomaly"]]
    if anomalies.empty:
        print(f"No spend anomalies detected for resource {args.resource_id}.")
        return

    for _, anomaly in anomalies.iterrows():
        print(
            f"Anomaly: {args.resource_id} on {anomaly['usage_date'].date()} "
            f"spent ${anomaly['daily_cost']:,.2f} "
            f"(Isolation Forest score {anomaly['anomaly_score']:.4f})"
        )
        if args.webhook_url:
            try:
                send_webhook_alert(args.webhook_url, args.resource_id, anomaly)
            except requests.RequestException as exc:
                status = (
                    f"HTTP {exc.response.status_code}"
                    if exc.response is not None
                    else type(exc).__name__
                )
                parser.error(f"Webhook delivery failed: {status}")
            print("Webhook alert sent.")
        else:
            print(
                "No webhook configured; set FINOPSFLOW_ALERT_WEBHOOK_URL "
                "or pass --webhook-url to send alerts."
            )


if __name__ == "__main__":
    main()
