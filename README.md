# Follow-Up Opportunity Engine
**AI-powered maintenance recall and revenue opportunity tool for a Rhode Island plumbing company.**

Automatically scores the customer base every Monday, drafts personalized SMS messages via Google Gemini, and surfaces a prioritized outreach queue for the office manager to review and approve — in under 15 minutes per week.

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. (Optional) Add Gemini API key for AI-generated messages
cp .env.example .env
# Edit .env — add GOOGLE_API_KEY from aistudio.google.com
# Without a key, the tool uses smart templates. Works either way.

# 3. Generate sample data (if not already present)
python data/generate_mock_data.py

# 4. Run
streamlit run src/app.py
```

---

## What It Does

The office manager opens the app on Monday morning and sees 15 prioritized customers to contact that week — each with a ready-to-send SMS and a specific recommended action. She clicks "Approve & Send All" or reviews individually. That's it.

| Component | Role |
|---|---|
| `data/mock_customers.csv` + `mock_jobs.csv` | 300 customers, 4,499 jobs — calibrated to CIM financials (~$1.2M TTM) |
| `src/data_loader.py` | Loads CSV, normalizes service types, computes recency/frequency |
| `src/scorer.py` | Rule-based priority scoring — every point is labeled, no black box; open tech notes boost score +15 |
| `src/outreach.py` | Gemini drafts personalized SMS per customer (template fallback if no API key) |
| `src/sender.py` | Simulated SMS send — logs to console; swap for Twilio in production |
| `src/scheduler.py` | APScheduler runs queue build every Monday 8am automatically |
| `src/db.py` | SQLite tracks queue, sent messages, opportunity notes, parts log, return trips |
| `src/app.py` | Streamlit UI: three tabs — Outreach Queue · Business Intelligence · Tech Log |

**Tab overview:**

| Tab | User | Purpose |
|---|---|---|
| 📋 Outreach Queue | Office manager | Review prioritized customers, read tech notes, approve and send SMS |
| 📊 Business Intelligence | Owner | P&L dashboard — maintenance gap, revenue trend, parts & return trip cost |
| 🔧 Tech Log | Plumber | After each job: log parts used, flag return trips, note upsell observations |

---

## Scoring Logic

Every customer gets a labeled point total. The office manager can see exactly why each person was surfaced.

| Signal | Points |
|---|---|
| Last service: boiler repair/install | +30 |
| Last service: steam radiator | +25 |
| Last service: water heater | +22 |
| Not seen in 12+ months | +25 |
| 9–12 months since last service | +15 |
| 6–9 months since last service | +8 |
| 5+ lifetime jobs | +15 |
| 3–4 lifetime jobs | +10 |
| Lifetime spend > $2,000 | +10 |
| Lifetime spend $800–2,000 | +5 |
| Last job was emergency | +5 |
| Long-term install customer (3+ yrs, boiler/WH install) | +12 |
| VIP customer (8+ jobs or $5K+ lifetime spend) | +8 |
| Tech logged an open follow-up opportunity note | +15 |
| Contacted in last 60 days | −20 |

Scores ≥ 60 = High priority (green). 35–59 = Medium (yellow). Below 35 = Low (red).

---

## Facts vs. Assumptions

**Facts from the CIM:**
- TTM revenue: ~$1.235M
- TTM EBITDA: ~$509K (41% EBITDA margin)
- Gross profit margin: 57.2% ($706K gross profit / $1.235M revenue)
- 6 total employees: 3 licensed plumbers, 1 apprentice, 1 office manager, 1 owner
- Field service software: Housecall Pro
- 80% repeat customer rate (stated in CIM)
- Zero formal maintenance contracts currently exist
- 2023 revenue dip: ~−20% YoY (staffing transition)
- Water filtration services were dropped — flagged as re-introduction opportunity
- Crown Boiler is their primary boiler supplier

**Modeling assumptions (for demo purposes):**
- Maintenance contract price: $280/yr — based on RI residential HVAC/plumbing market rates
- Maintenance contract conversion: 15–25% — conservative for warm outreach to existing customers
- Lapsed customer re-engagement rate: 25% — prior customers receiving a personal SMS
- Filtration take rate: 15% — from boiler/WH install customers
- Atlas Filtration avg install: $850–2,400 (midpoint: $1,625)
- 57% gross margin applies to contract revenue — treating as planned work at full margin

---

## Business Impact Model

| Opportunity | Addressable Pool | Conversion | Revenue | EBITDA (57%) |
|---|---|---|---|---|
| Maintenance contracts | ~270 eligible × $280/yr | 25% | ~$18,900 new ARR | ~$10,800 |
| Lapsed recovery | ~40 lapsed × avg $1,100/job | 25% | ~$11,000 one-time | ~$6,300 |
| Filtration re-introduction | ~200 install customers × $1,625 | 15% | ~$48,750 one-time | ~$27,900 |

**Conservative combined impact: ~$50–70K incremental revenue in year one. No new headcount.**

The maintenance contract opportunity compounds — each contract renews annually and smooths the $75–98K summer revenue floor that currently causes technician idle time.

---

## Production Deployment

**Step 1 — Connect to Housecall Pro**
HCP exports jobs and customers as CSV from the Reports tab. The `load_data()` function in `src/data_loader.py` already normalizes common HCP field names (`drain cleaning` → `drain_cleaning`, etc.). Production setup: weekly scheduled export from HCP → drop into watched directory → tool auto-refreshes on next load.

**Step 2 — Enable real SMS**
Replace the `send_batch()` stub in `src/sender.py` with a Twilio API call. Estimated setup time: 2 hours. Cost: ~$0.0079/SMS = negligible for 60 messages/month.

**Step 3 — Host the app**
Deploy Streamlit on Railway.app or a $5/mo VPS. SQLite DB persists on disk. Total monthly infra cost: ~$5–10.

**Step 4 — Close the loop**
Add a Twilio inbound webhook to `src/db.py` that marks customers as "responded" when they reply. This feeds the conversion tracking on the dashboard.

**Step 5 — Expand data inputs**
Additional HCP fields that would sharpen recommendations:
- `job_notes` free text — feed to AI for upsell signal detection
- Equipment make/model and install year — precision maintenance scheduling
- Invoice line items — identify deferred work flagged but not booked

---

## Weekly Workflow

**Before this tool (current state):**
- Office manager fields inbound calls only — no proactive outreach
- Revenue follows weather and emergencies; June–August is dead time
- Maintenance contract opportunity exists in the CIM but is never pitched

**After this tool:**
| Day | Action | Who | Time |
|---|---|---|---|
| Monday 8am | Tool auto-builds outreach queue (background scheduler) | — | 0 min |
| Monday morning | Office manager reviews 15 cards, reads tech notes, clicks Approve | Office manager | 10–15 min |
| After each job | Tech opens Tech Log tab, logs parts used, flags return trip if needed, notes anything worth following up | Plumber | 2 min/job |
| Following Monday | Tech notes boost that customer's score + auto-personalize their SMS | — | 0 min |

Net new time per week: ~15 minutes for the office manager, ~2 minutes per job for techs. The tech habit is the key unlock — field data flowing into outreach is what separates this from a basic SMS blast.

---

## How to Measure Success

**Week 1–4 (adoption):**
- Is the office manager opening the tool each Monday?
- Are messages being approved and sent? (check `outreach_log` table in SQLite)

**Month 1–3 (early signal):**
- Reply rate on SMS (target: 15–20% for warm outreach to prior customers)
- Bookings attributed to outreach (ask customers: "Did you get our text?")
- Number of maintenance contracts sold — starts at 0; any positive number validates the pitch

**Month 3–12 (P&L impact):**
- New ARR from maintenance contracts (track in HCP)
- Revenue in June–August vs. prior year baseline (seasonality smoothing)
- Avg jobs per customer YoY (repeat frequency increasing = tool working)

**Target at 6 months:** 25+ maintenance contracts sold, 10+ lapsed customers re-activated, summer revenue +10% vs. prior year.

---

## Change Management

**Who uses it:**
- Primary: office manager — reviews and sends queue (Monday, 15 min)
- Secondary: owner — monitors Business Intelligence tab
- Optional: technicians — log opportunity notes after visits

**Adoption risks and mitigations:**

| Risk | Mitigation |
|---|---|
| Office manager skeptical of AI messages | She edits every message before sending — nothing goes out without her review |
| Techs won't log notes | Frame as "flag it for a follow-up call" — use language they already use, not AI language |
| Owner worried about annoying customers | 60-day cooldown prevents repeat contact; messages read like a neighbor, not a campaign |
| HCP CSV format changes | `normalize_service_type()` handles common variants; flag new types in first month |

**Training:** One 20-minute walkthrough with the office manager. If she uses Housecall Pro, she can use this.

---

## Known Limitations

- Simulated SMS only — real sending requires Twilio (2-hour integration, not included)
- No live HCP connection — demo uses generated data; CSV import is the production bridge
- No inbound response tracking yet — the DB schema supports it, Twilio webhook not wired up
- Scheduling is advisory — the tool says who to contact, not when to schedule (HCP handles that)
- Maintenance contract pricing is an assumption — the owner should set the final price

---

## Loom Walkthrough Outline (12–15 min)

**0:00–1:30 — The problem**
"This company has $1.235M TTM revenue and an 80% repeat customer rate — but zero maintenance contracts. Every dollar of revenue is reactive. June, July, August: dead time. This tool changes that."

**1:30–4:00 — Tab 1: The Queue**
Open the app. Show the 15-customer list. Click into one card:
- Score breakdown: explain why this customer was surfaced
- **Recommended action label** — "Offer first annual Crown Boiler maintenance plan ($280/yr)"
- SMS preview: read it aloud — it sounds like a real local business, not a marketing blast
- Click "Send" — show the console log

**4:00–5:30 — The tech notes feature**
Add a note to a customer ("Water heater looks original, ~2003 install, customer asked about cost"). Click Save. Watch the SMS regenerate referencing the observation. This is the differentiator — field data flowing into the next outreach, automatically.

**5:30–8:30 — Tab 2: Business Intelligence**
Walk through the maintenance contract hero card — show the EBITDA math live ($0 current → specific dollar path to new EBITDA).
Show the 36-month chart: point to the January peak annotation, the 2023 dip label, the summer floor band.
"Maintenance contracts create a base that doesn't disappear in June."

**8:30–10:30 — Deployment story**
"Streamlit on Railway.app — $5/mo. Twilio SMS — $0.008/message. HCP CSV export drops in weekly. The office manager's Monday takes 15 minutes instead of zero. That's the whole implementation."

**10:30–12:30 — How I'd test if embedded**
"Run it for 60 days alongside the existing process. Measure SMS reply rate. Track contracts signed. If 5 customers sign a $280 contract in the first 60 days, that's $1,400 ARR and $800 EBITDA — the tool has paid for itself and proven the model."

**12:30–14:00 — Honest tradeoffs**
"The 25% conversion assumption is optimistic for month one. Real-world might start at 10–12%. The messaging gets sharper as techs log more notes and we see which customers respond. The biggest risk isn't the technology — it's whether the office manager uses it consistently in week 3, not just week 1."
