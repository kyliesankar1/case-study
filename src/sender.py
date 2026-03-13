"""
SMS sender — simulated for prototype (logs to console).
In production: swap _send_sms() body for Twilio API call.

Production swap-in:
    from twilio.rest import Client
    client = Client(account_sid, auth_token)
    client.messages.create(to=phone, from_=twilio_number, body=message)
"""

import logging
from datetime import datetime
from src.db import log_outreach, update_queue_status

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [SENDER] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _send_sms(phone: str, message: str) -> bool:
    """
    Simulated SMS send. Logs to console.
    Replace this function body with Twilio in production.
    """
    logger.info(f"SMS → {phone}")
    logger.info(f"  Message: {message}")
    logger.info(f"  Status: delivered (simulated)")
    return True


def send_outreach(customer_id: int, name: str, phone: str, message: str, run_date: str) -> bool:
    """
    Send an outreach SMS and record it in the database.
    Returns True on success.
    """
    logger.info(f"--- Outreach: {name} (ID {customer_id}) ---")
    success = _send_sms(phone, message)

    if success:
        log_outreach(customer_id=customer_id, run_date=run_date, message=message)
        update_queue_status(run_date=run_date, customer_id=customer_id, status="sent")
        logger.info(f"  Logged to DB ✓")
    else:
        logger.error(f"  Failed to send to {name}")

    return success


def send_batch(customers: list[dict], run_date: str) -> tuple[int, int]:
    """
    Send outreach to a list of customers from the weekly queue.
    Each dict must have: customer_id, name, phone, sms_message.
    Returns (sent_count, failed_count).
    """
    sent, failed = 0, 0
    logger.info(f"=== Batch send: {len(customers)} customers | {datetime.now().strftime('%Y-%m-%d %H:%M')} ===")

    for c in customers:
        ok = send_outreach(
            customer_id=c["customer_id"],
            name=c["name"],
            phone=c["phone"],
            message=c["sms_message"],
            run_date=run_date,
        )
        if ok:
            sent += 1
        else:
            failed += 1

    logger.info(f"=== Batch complete: {sent} sent, {failed} failed ===")
    return sent, failed
