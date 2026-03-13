"""
Rule-based priority scoring for the outreach queue.

Fully transparent — every point is labeled so the office manager
can see exactly why a customer was surfaced. No black box.
"""

import pandas as pd
from datetime import datetime
from src.db import get_recently_contacted, get_customers_with_open_notes

# Score thresholds for badge display
TIER_HIGH   = 60
TIER_MEDIUM = 35


def score_customer(row: pd.Series, recently_contacted: set[int], customers_with_notes: set[int] | None = None) -> tuple[float, dict]:
    """
    Score a single customer row. Returns (total_score, breakdown_dict).
    breakdown_dict maps reason_label -> points for UI display.
    """
    breakdown = {}
    cid = int(row["customer_id"])

    # --- Primary signal: service type ---
    stype = str(row.get("last_service_type", ""))
    if stype in ("boiler_install", "boiler_repair"):
        breakdown["Boiler customer — prime maintenance contract candidate"] = 30
    elif stype in ("steam_radiator",):
        breakdown["Steam system customer — annual service opportunity"] = 25
    elif stype in ("water_heater_install", "water_heater_repair"):
        breakdown["Water heater customer — maintenance contract opportunity"] = 22

    # --- Recency signals ---
    days = row.get("days_since_last_service", 0)
    if pd.isna(days):
        days = 999
    days = int(days)

    if days > 365:
        breakdown["Not seen in over a year — overdue for follow-up"] = 25
    elif days > 270:
        breakdown["Approaching annual service window (9–12 months)"] = 15
    elif days > 180:
        breakdown["6–9 months since last service"] = 8

    # --- Loyalty signals ---
    total_jobs = int(row.get("total_jobs", 0))
    if total_jobs >= 5:
        breakdown[f"Loyal customer — {total_jobs} lifetime jobs"] = 15
    elif total_jobs >= 3:
        breakdown[f"Repeat customer — {total_jobs} lifetime jobs"] = 10

    total_spend = float(row.get("total_spend", 0))
    if total_spend > 2000:
        breakdown[f"High-value customer — ${total_spend:,.0f} lifetime spend"] = 10
    elif total_spend > 800:
        breakdown[f"Strong spend history — ${total_spend:,.0f} lifetime"] = 5

    # --- VIP signal: 8+ jobs OR $5K+ lifetime spend ---
    if total_jobs >= 8 or total_spend >= 5000:
        breakdown[f"VIP customer — {total_jobs} jobs, ${total_spend:,.0f} lifetime spend"] = 8

    # --- Emergency history (receptive to prevention messaging) ---
    if row.get("last_job_emergency"):
        breakdown["Last job was emergency — receptive to preventive maintenance"] = 5

    # --- Filtration upsell signal (per CIM: dropped service, re-introduction opportunity) ---
    customer_since = row.get("customer_since")
    if customer_since is not None and not pd.isna(customer_since):
        try:
            years_as_customer = (datetime.now() - pd.to_datetime(customer_since)).days / 365
            if years_as_customer >= 3 and stype in ("boiler_install", "water_heater_install"):
                breakdown["Long-term install customer — candidate for water filtration consultation"] = 12
        except Exception:
            pass

    # --- Tech note signal (field data from the Tech Log) ---
    if customers_with_notes and cid in customers_with_notes:
        breakdown["Tech flagged a follow-up opportunity — note logged"] = 15

    # --- Cooldown penalty ---
    if cid in recently_contacted:
        breakdown["⚠ Contacted in last 60 days — penalty applied"] = -20

    total = sum(breakdown.values())
    return float(total), breakdown


def build_scored_queue(summary_df: pd.DataFrame, top_n: int = 15) -> pd.DataFrame:
    """
    Score all customers, sort descending, return top N with score + breakdown.
    Excludes customers with score <= 0.
    """
    recently_contacted   = get_recently_contacted(days=60)
    customers_with_notes = get_customers_with_open_notes()

    scores = []
    breakdowns = []
    for _, row in summary_df.iterrows():
        score, breakdown = score_customer(row, recently_contacted, customers_with_notes)
        scores.append(score)
        breakdowns.append(breakdown)

    summary_df = summary_df.copy()
    summary_df["priority_score"] = scores
    summary_df["score_breakdown"] = breakdowns

    queue = (
        summary_df[summary_df["priority_score"] > 0]
        .sort_values("priority_score", ascending=False)
        .head(top_n)
        .reset_index(drop=True)
    )
    return queue


def score_tier(score: float) -> str:
    if score >= TIER_HIGH:
        return "high"
    elif score >= TIER_MEDIUM:
        return "medium"
    return "low"


def estimated_opportunity(queue_df: pd.DataFrame, conversion_rate: float = 0.15, avg_job_value: float = 350.0) -> float:
    """Conservative revenue estimate: top-of-funnel × conversion × avg ticket."""
    return len(queue_df) * conversion_rate * avg_job_value
