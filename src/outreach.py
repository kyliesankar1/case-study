"""
AI-powered outreach message generation via Google Gemini (free tier).
Called once per customer when the weekly queue is built by the scheduler.
Uses gemini-1.5-flash — free, fast, high quality.

To get a free API key: aistudio.google.com → Get API key
"""

import os
from google import genai
from dotenv import load_dotenv

load_dotenv()

CALENDLY_URL = os.getenv("CALENDLY_URL", "https://calendly.com/ri-plumbing/service")
MODEL = "gemini-1.5-flash"

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))
    return _client


def _template_sms(first_name: str, service_label: str, is_maintenance_candidate: bool,
                  is_vip: bool = False) -> str:
    """Fallback template when no API key is configured."""
    if is_vip and is_maintenance_candidate:
        return (
            f"Hi {first_name}, as one of our best customers we'd love to set you up on our "
            f"new priority maintenance plan — first in line all year. Book here: {CALENDLY_URL}"
        )
    if is_maintenance_candidate:
        return (
            f"Hi {first_name}, time for your annual {service_label} checkup. "
            f"Book a slot here: {CALENDLY_URL}"
        )
    if is_vip:
        return (
            f"Hi {first_name}, we appreciate your loyalty — it's been a while and we wanted "
            f"to check in. Anything we can help with? {CALENDLY_URL}"
        )
    return (
        f"Hi {first_name}, checking in since your last {service_label} — "
        f"let us know if anything needs attention: {CALENDLY_URL}"
    )


def _template_summary(stats: dict) -> str:
    """Fallback summary when no API key is configured."""
    return (
        f"**{stats.get('queue_size', 0)} customers ready for outreach** — "
        f"estimated ${stats.get('estimated_opportunity', 0):,.0f} revenue opportunity this week.\n"
        f"**{stats.get('top_service', 'Boiler Repair')} leads service volume** — "
        f"prioritize maintenance contract conversations with boiler customers.\n"
        f"**{stats.get('busiest_day', 'Tuesday')} is your busiest day** — "
        f"schedule outreach follow-ups earlier in the week for faster response."
    )


def draft_sms(
    customer_name: str,
    last_service_type: str,
    last_service_date: str,
    days_since: int,
    total_jobs: int,
    is_maintenance_candidate: bool,
    opportunity_note: str = "",
    is_vip: bool = False,
) -> str:
    """
    Generate a personalized SMS outreach message under 160 characters.
    Falls back to a template if GOOGLE_API_KEY is not set.
    """
    service_label = last_service_type.replace("_", " ").title()
    first_name = customer_name.split()[0]

    if not os.getenv("GOOGLE_API_KEY"):
        if opportunity_note:
            return (
                f"Hi {first_name}, following up from your last visit — our tech noted "
                f"something worth addressing. Book a quick consult: {CALENDLY_URL}"
            )
        return _template_sms(first_name, service_label, is_maintenance_candidate, is_vip)

    # Add Crown Boiler brand context for boiler jobs
    boiler_note = ""
    if "boiler" in last_service_type.lower():
        boiler_note = " (Crown Boiler system)"

    # VIP context prefix
    vip_context = ""
    if is_vip:
        vip_context = (
            f"IMPORTANT: This is a VIP long-term customer with {total_jobs} lifetime jobs. "
            f"They are one of the company's most loyal customers. The message should feel personal, "
            f"warm, and acknowledge their loyalty — not generic. "
        )

    if opportunity_note:
        context = f"During a recent visit, the technician noted: \"{opportunity_note}\". This is a specific upsell or follow-up opportunity."
        goal = "Reference what the tech observed and offer to schedule a follow-up job to address it."
    elif is_maintenance_candidate:
        context = (
            f"The customer had {service_label}{boiler_note} service {days_since} days ago. "
            f"They've been a customer {total_jobs} times but have never had a formal annual maintenance plan — "
            f"the company currently offers no maintenance contracts, making this their first opportunity."
        )
        if is_vip:
            goal = "Offer a priority annual maintenance plan — frame it as an exclusive offer for their loyalty. They're first in line."
        else:
            goal = "Offer to set them up on an annual maintenance plan to prevent future breakdowns. Frame it as a first — we're now offering this."
    else:
        context = f"The customer's last service was {service_label}{boiler_note}, {days_since} days ago. They've used us {total_jobs} times."
        goal = "Check in and offer a follow-up service or seasonal inspection."

    prompt = f"""You are writing a friendly, personal SMS for a small local plumbing company in Rhode Island.

{vip_context}Customer first name: {first_name}
Last service: {service_label} ({days_since} days ago)
{context}
Goal: {goal}
Booking link: {CALENDLY_URL}

Write ONE SMS message. Rules:
- Under 160 characters total (including the booking link)
- Reference their specific last service naturally
- Sound like a small local business owner, not a marketing department
- No emojis. No exclamation points. Friendly but professional.
- End with the booking link

Return only the message text, nothing else."""

    try:
        response = _get_client().models.generate_content(model=MODEL, contents=prompt)
        return response.text.strip()
    except Exception:
        return _template_sms(first_name, service_label, is_maintenance_candidate, is_vip)



def draft_weekly_summary(stats: dict) -> str:
    """
    Generate a 3-bullet manager summary from dashboard stats.
    Falls back to a template if GOOGLE_API_KEY is not set.
    """
    prompt = f"""You are writing a concise weekly summary for the owner of a small plumbing company in Rhode Island.

Here are this week's operational stats:
- Outreach queue: {stats.get('queue_size', 0)} customers queued
- Messages sent this week: {stats.get('sent_this_week', 0)}
- Estimated revenue opportunity: ${stats.get('estimated_opportunity', 0):,.0f}
- Top service type last 30 days: {stats.get('top_service', 'N/A')}
- Repeat customer rate (last 90 days): {stats.get('repeat_rate', 0):.0%}
- Busiest day of week: {stats.get('busiest_day', 'N/A')}
- Revenue last 30 days: ${stats.get('revenue_30d', 0):,.0f}

Write exactly 3 short bullet points. Each bullet:
- Starts with a bolded key insight (e.g. **Boiler season is here**)
- Is one sentence
- Is specific and actionable, not generic
- Connects to revenue or operations

Return only the 3 bullets, one per line, no numbering."""

    if not os.getenv("GOOGLE_API_KEY"):
        return _template_summary(stats)

    try:
        response = _get_client().models.generate_content(model=MODEL, contents=prompt)
        return response.text.strip()
    except Exception:
        return _template_summary(stats)

