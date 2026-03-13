"""
Load and merge customer + job CSVs from House Call Pro (or mock data).
Computes derived fields used by the scorer and UI.
"""

import pandas as pd
from pathlib import Path
from datetime import datetime

DATA_DIR = Path(__file__).parent.parent / "data"

# Normalize free-text service type names from HCP exports
SERVICE_TYPE_MAP = {
    "drain cleaning":           "drain_cleaning",
    "drain":                    "drain_cleaning",
    "boiler repair":            "boiler_repair",
    "boiler service":           "boiler_repair",
    "boiler installation":      "boiler_install",
    "boiler install":           "boiler_install",
    "water heater repair":      "water_heater_repair",
    "water heater service":     "water_heater_repair",
    "water heater installation":"water_heater_install",
    "water heater install":     "water_heater_install",
    "fixture repair":           "fixture_repair",
    "faucet repair":            "fixture_repair",
    "fixture installation":     "fixture_install",
    "fixture install":          "fixture_install",
    "emergency leak":           "emergency_leak",
    "emergency":                "emergency_leak",
    "pipe repair":              "pipe_repair",
    "steam radiator":           "steam_radiator",
    "radiator":                 "steam_radiator",
}

MAINTENANCE_CONTRACT_SERVICES = {"boiler_repair", "boiler_install", "steam_radiator", "water_heater_repair", "water_heater_install"}


def normalize_service_type(raw: str) -> str:
    cleaned = str(raw).strip().lower()
    return SERVICE_TYPE_MAP.get(cleaned, cleaned.replace(" ", "_"))


def load_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load customers and jobs, return (customers_df, jobs_df)."""
    customers = pd.read_csv(DATA_DIR / "mock_customers.csv", parse_dates=["customer_since"])
    jobs = pd.read_csv(DATA_DIR / "mock_jobs.csv", parse_dates=["job_date"])
    jobs["service_type"] = jobs["service_type"].apply(normalize_service_type)
    jobs["is_emergency"] = jobs["is_emergency"].astype(bool)
    return customers, jobs


def build_customer_summary(customers: pd.DataFrame, jobs: pd.DataFrame) -> pd.DataFrame:
    """
    Merge customer profiles with derived job metrics.
    Returns one row per customer with everything the scorer needs.
    """
    today = datetime.today()

    # Per-customer aggregates
    agg = jobs.groupby("customer_id").agg(
        total_jobs=("job_id", "count"),
        total_spend=("job_value", "sum"),
        last_service_date=("job_date", "max"),
        first_job_date=("job_date", "min"),
    ).reset_index()

    # Last service type (most recent job's service_type)
    last_job = (
        jobs.sort_values("job_date")
        .groupby("customer_id")
        .last()
        .reset_index()[["customer_id", "service_type", "job_value", "is_emergency"]]
        .rename(columns={
            "service_type": "last_service_type",
            "job_value":    "last_job_value",
            "is_emergency": "last_job_emergency",
        })
    )

    # Merge everything
    summary = customers.merge(agg, on="customer_id", how="left")
    summary = summary.merge(last_job, on="customer_id", how="left")

    # Fill missing (customers with no jobs in window — shouldn't happen with mock data)
    summary["total_jobs"] = summary["total_jobs"].fillna(0).astype(int)
    summary["total_spend"] = summary["total_spend"].fillna(0.0)

    # Derived time fields
    summary["days_since_last_service"] = (
        today - summary["last_service_date"]
    ).dt.days

    summary["is_maintenance_candidate"] = summary["last_service_type"].isin(MAINTENANCE_CONTRACT_SERVICES)

    return summary


def get_job_history(jobs: pd.DataFrame, customer_id: int) -> pd.DataFrame:
    """Return full job history for one customer, newest first."""
    return (
        jobs[jobs["customer_id"] == customer_id]
        .sort_values("job_date", ascending=False)
        .reset_index(drop=True)
    )
