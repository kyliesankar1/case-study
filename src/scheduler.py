"""
Weekly queue scheduler.

Runs every Monday at 8am automatically (via APScheduler background thread).
Also callable manually from the Streamlit UI via run_weekly_job().

On each run:
  1. Score all customers
  2. Select top 15
  3. Generate personalized SMS via Claude
  4. Store in SQLite weekly_queue table
  5. Owner reviews in UI → clicks "Approve & Send All"
"""

import logging
from datetime import datetime, date
from apscheduler.schedulers.background import BackgroundScheduler

from src.data_loader import load_data, build_customer_summary
from src.scorer import build_scored_queue
from src.outreach import draft_sms
from src.db import init_db, upsert_queue_entry, get_queue_for_week, get_opportunity_notes

logger = logging.getLogger(__name__)

_scheduler = None
QUEUE_SIZE = 15


def run_weekly_job(run_date: str | None = None) -> int:
    """
    Build the outreach queue for a given week.
    run_date: ISO date string (YYYY-MM-DD), defaults to today.
    Returns the number of customers queued.
    """
    if run_date is None:
        run_date = date.today().isoformat()

    logger.info(f"[Scheduler] Running weekly queue build for {run_date}")
    init_db()

    customers, jobs = load_data()
    summary = build_customer_summary(customers, jobs)
    queue = build_scored_queue(summary, top_n=QUEUE_SIZE)

    if queue.empty:
        logger.warning("[Scheduler] No customers to queue.")
        return 0

    count = 0
    for _, row in queue.iterrows():
        cid = int(row["customer_id"])

        # Use the most recent open opportunity note (if any) to personalize the SMS
        notes = get_opportunity_notes(cid)
        latest_note = notes[0]["note"] if notes else ""

        # Derive VIP status from score breakdown
        breakdown = row.get("score_breakdown", {})
        is_vip = isinstance(breakdown, dict) and any("VIP" in k for k in breakdown)

        # Generate personalized SMS via Gemini
        try:
            sms = draft_sms(
                customer_name=str(row["name"]),
                last_service_type=str(row.get("last_service_type", "service")),
                last_service_date=str(row["last_service_date"])[:10] if row.get("last_service_date") is not None else "recently",
                days_since=int(row.get("days_since_last_service", 0)),
                total_jobs=int(row.get("total_jobs", 1)),
                is_maintenance_candidate=bool(row.get("is_maintenance_candidate", False)),
                opportunity_note=latest_note,
                is_vip=is_vip,
            )
        except Exception as e:
            logger.error(f"[Scheduler] Claude error for customer {cid}: {e}")
            sms = f"Hi {row['name'].split()[0]}, it's been a while since your last service. Ready to schedule a checkup? https://calendly.com/ri-plumbing/service"

        upsert_queue_entry(
            run_date=run_date,
            customer_id=cid,
            priority_score=float(row["priority_score"]),
            sms_message=sms,
        )
        count += 1
        logger.info(f"[Scheduler] Queued: {row['name']} (score={row['priority_score']:.0f})")

    logger.info(f"[Scheduler] Done. {count} customers queued for {run_date}.")
    return count


def queue_exists_for_today() -> bool:
    today = date.today().isoformat()
    return len(get_queue_for_week(today)) > 0


def start_scheduler():
    """
    Start APScheduler background thread.
    Runs run_weekly_job every Monday at 8:00am.
    Called once when the Streamlit app initializes.
    """
    global _scheduler
    if _scheduler is not None:
        return

    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        func=run_weekly_job,
        trigger="cron",
        day_of_week="mon",
        hour=8,
        minute=0,
        id="weekly_outreach_queue",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info("[Scheduler] Started. Weekly job scheduled for Monday 8:00am.")
