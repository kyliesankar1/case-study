"""
Follow-Up Opportunity Engine — Streamlit UI
A weekly outreach tool for a small Rhode Island plumbing company.

Tabs:
  1. Outreach Queue  — office manager reviews and approves messages
  2. Business Intelligence — owner sees specific P&L insights with dollar amounts
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import date, datetime

from src.db import (init_db, get_queue_for_week, update_queue_status, get_outreach_stats,
                    add_opportunity_note, get_opportunity_notes, close_opportunity_note,
                    get_all_open_opportunities,
                    log_part, get_parts_for_customer, get_parts_analytics, get_parts_by_service_type,
                    get_return_trip_suggestions, get_return_trip_analytics,
                    seed_demo_parts)
from src.data_loader import load_data, build_customer_summary, get_job_history
from src.scorer import build_scored_queue, score_tier, estimated_opportunity
from src.sender import send_batch
from src.scheduler import run_weekly_job, queue_exists_for_today, start_scheduler
from src.outreach import draft_weekly_summary

# ── Recommended action mapping ─────────────────────────────────────────────────
def is_vip_customer(breakdown: dict) -> bool:
    return isinstance(breakdown, dict) and any("VIP" in k for k in breakdown)


def recommended_action(breakdown: dict, last_service_type: str) -> str:
    """Derive the single most actionable next step from a customer's score breakdown."""
    keys = list(breakdown.keys())
    vip = is_vip_customer(breakdown)

    if any("filtration" in k for k in keys):
        return "Offer Atlas Filtration consultation ($850–2,400)"
    if any("boiler" in k.lower() for k in keys) and "maintenance" in " ".join(keys).lower():
        if vip:
            return "Offer VIP priority Crown Boiler annual package (priority response + $280/yr plan)"
        return "Offer first annual Crown Boiler maintenance plan ($280/yr)"
    if any("water heater" in k.lower() for k in keys) and "maintenance" in " ".join(keys).lower():
        if vip:
            return "Offer VIP priority water heater maintenance package (priority response + $280/yr)"
        return "Offer annual water heater maintenance plan ($280/yr)"
    if any("steam" in k.lower() for k in keys):
        return "Schedule annual steam system balance + air vent service"
    if any("emergency" in k.lower() for k in keys):
        return "Follow up post-emergency — offer preventive maintenance inspection"
    if any("lapsed" in k.lower() or "year" in k.lower() for k in keys):
        if vip:
            return "VIP re-engagement — personal call + priority scheduling offer"
        return "Re-engagement outreach — schedule seasonal inspection"
    return "Schedule follow-up service or inspection"


# ── Page config ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Follow-Up Opportunity Engine",
    page_icon="🔧",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Styling ─────────────────────────────────────────────────────────────────────
st.markdown("""
<style>
    .main { padding-top: 1rem; }
    .score-high   { background:#d4edda; color:#155724; padding:3px 10px; border-radius:12px; font-weight:600; font-size:0.85rem; }
    .score-medium { background:#fff3cd; color:#856404; padding:3px 10px; border-radius:12px; font-weight:600; font-size:0.85rem; }
    .score-low    { background:#f8d7da; color:#721c24; padding:3px 10px; border-radius:12px; font-weight:600; font-size:0.85rem; }
    .sms-box {
        background: #e8f4fd;
        border-left: 4px solid #1f77b4;
        padding: 12px 16px;
        border-radius: 6px;
        font-family: monospace;
        font-size: 0.92rem;
        line-height: 1.5;
    }
    .opportunity-card {
        background: #f0fdf4;
        border: 1px solid #86efac;
        border-left: 5px solid #16a34a;
        border-radius: 8px;
        padding: 16px 20px;
    }
    .risk-card {
        background: #fff7ed;
        border: 1px solid #fdba74;
        border-left: 5px solid #ea580c;
        border-radius: 8px;
        padding: 16px 20px;
    }
    .insight-number { font-size: 2rem; font-weight: 700; line-height: 1.1; }
    .insight-label  { font-size: 0.82rem; color: #6b7280; margin-top: 2px; }
    .stButton>button { border-radius: 6px; }
    h1 { font-size: 1.6rem !important; }
    h2 { font-size: 1.25rem !important; }
</style>
""", unsafe_allow_html=True)


# ── Init ────────────────────────────────────────────────────────────────────────
init_db()
seed_demo_parts()

if "scheduler_started" not in st.session_state:
    start_scheduler()
    st.session_state.scheduler_started = True

TODAY = date.today().isoformat()


# ── Load data ───────────────────────────────────────────────────────────────────
@st.cache_data(ttl=300)
def load_summary():
    customers, jobs = load_data()
    summary = build_customer_summary(customers, jobs)
    return customers, jobs, summary


customers_df, jobs_df, summary_df = load_summary()

# Use the most recent date in the dataset as the reference point.
# This prevents empty metrics when demo data doesn't extend to today.
jobs_df["job_date"] = pd.to_datetime(jobs_df["job_date"])
AS_OF = jobs_df["job_date"].max()


# ── Auto-run queue if not yet built today ───────────────────────────────────────
if "queue_built" not in st.session_state:
    if not queue_exists_for_today():
        with st.spinner("Building this week's outreach queue..."):
            run_weekly_job(run_date=TODAY)
    st.session_state.queue_built = True


# ── Helper: load queue with customer details ────────────────────────────────────
def load_queue_with_details(run_date: str) -> pd.DataFrame:
    queue_rows = get_queue_for_week(run_date)
    if not queue_rows:
        return pd.DataFrame()

    queue_df = pd.DataFrame(queue_rows)
    scored = build_scored_queue(summary_df, top_n=50)

    scored_slim = scored[[
        "customer_id", "name", "phone", "email", "city",
        "last_service_type", "last_service_date", "days_since_last_service",
        "total_jobs", "total_spend", "score_breakdown", "priority_score",
    ]]
    merged = queue_df.merge(scored_slim, on="customer_id", how="left", suffixes=("_db", "_live"))
    merged["priority_score"] = merged["priority_score_db"].fillna(merged["priority_score_live"])
    return merged.sort_values("priority_score", ascending=False).reset_index(drop=True)


# ── Tabs ────────────────────────────────────────────────────────────────────────
tab1, tab2, tab3 = st.tabs(["📋  Outreach Queue", "📊  Business Intelligence", "🔧  Tech Log"])


# ══════════════════════════════════════════════════════════════════════════════
# TAB 1 — OUTREACH QUEUE
# ══════════════════════════════════════════════════════════════════════════════
with tab1:
    queue_df = load_queue_with_details(TODAY)

    pending_count = len(queue_df[queue_df["status"] == "pending"]) if not queue_df.empty else 0
    sent_count    = len(queue_df[queue_df["status"] == "sent"])    if not queue_df.empty else 0
    opp           = estimated_opportunity(queue_df[queue_df["status"] == "pending"]) if not queue_df.empty else 0

    col_title, col_run = st.columns([4, 1])
    with col_title:
        st.markdown("## 🔧 Follow-Up Opportunity Engine")
        st.caption(f"Week of {datetime.strptime(TODAY, '%Y-%m-%d').strftime('%B %d, %Y')}  ·  Auto-refreshes every Monday at 8am")
    with col_run:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("↺  Rebuild Queue", use_container_width=True, type="secondary"):
            with st.spinner("Rebuilding..."):
                run_weekly_job(run_date=TODAY)
            st.cache_data.clear()
            st.rerun()

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Customers Queued",  len(queue_df) if not queue_df.empty else 0)
    k2.metric("Pending Send",      pending_count)
    k3.metric("Sent This Run",     sent_count)
    k4.metric("Est. Revenue Opp.", f"${opp:,.0f}")

    st.divider()

    if queue_df.empty:
        st.info("No queue for today. Click 'Rebuild Queue' to generate one.")
        st.stop()

    filter_col, spacer = st.columns([2, 5])
    with filter_col:
        status_filter = st.selectbox(
            "Show", ["All", "Pending only", "Sent only"],
            label_visibility="collapsed"
        )

    if status_filter == "Pending only":
        display_df = queue_df[queue_df["status"] == "pending"]
    elif status_filter == "Sent only":
        display_df = queue_df[queue_df["status"] == "sent"]
    else:
        display_df = queue_df

    pending_rows = queue_df[queue_df["status"] == "pending"]
    if not pending_rows.empty:
        send_col, _ = st.columns([2, 5])
        with send_col:
            if st.button(
                f"✅  Approve & Send All ({len(pending_rows)} messages)",
                type="primary",
                use_container_width=True,
            ):
                to_send = []
                for _, r in pending_rows.iterrows():
                    to_send.append({
                        "customer_id": int(r["customer_id"]),
                        "name":        r.get("name", "Customer"),
                        "phone":       r.get("phone", "N/A"),
                        "sms_message": r.get("sms_message", ""),
                    })
                sent, failed = send_batch(to_send, run_date=TODAY)
                st.success(f"Sent {sent} messages. Check your terminal for delivery log.")
                st.cache_data.clear()
                st.rerun()

    st.markdown("")

    for idx, row in display_df.iterrows():
        score     = float(row.get("priority_score", 0))
        tier      = score_tier(score)
        status    = str(row.get("status", "pending"))
        name      = str(row.get("name", "Unknown"))
        city      = str(row.get("city", ""))
        stype     = str(row.get("last_service_type", "")).replace("_", " ").title()
        days      = row.get("days_since_last_service")
        days_str  = f"{int(days)}d ago" if days and not pd.isna(days) else "Unknown"
        phone     = str(row.get("phone", "N/A"))
        raw_breakdown = row.get("score_breakdown", {})
        breakdown = raw_breakdown if isinstance(raw_breakdown, dict) else {}
        sms_msg   = str(row.get("sms_message", ""))

        vip = is_vip_customer(breakdown)
        badge_html = f'<span class="score-{tier}">Score {score:.0f}</span>'
        if vip:
            badge_html += ' &nbsp;<span style="background:#fef3c7;color:#92400e;padding:3px 10px;border-radius:12px;font-weight:600;font-size:0.85rem;">★ VIP</span>'
        if status == "sent":
            badge_html += ' &nbsp;<span style="color:#6c757d;font-size:0.8rem;">✓ Sent</span>'

        label = f"**{name}** — {city} · {stype} · {days_str}"

        with st.expander(label, expanded=False):
            left, right = st.columns([3, 2])

            with left:
                st.markdown(badge_html, unsafe_allow_html=True)
                action = recommended_action(breakdown, row.get("last_service_type", ""))
                st.markdown(
                    f'<div style="background:#eff6ff;border-left:4px solid #2563eb;padding:7px 12px;'
                    f'border-radius:4px;margin:8px 0;font-size:0.88rem;">'
                    f'<strong>Recommended action:</strong> {action}</div>',
                    unsafe_allow_html=True
                )
                st.markdown("**Why this customer?**")
                for reason, pts in breakdown.items():
                    color = "#155724" if pts > 0 else "#721c24"
                    sign  = "+" if pts > 0 else ""
                    st.markdown(
                        f'<span style="color:{color};font-size:0.85rem;">● {reason} ({sign}{pts})</span>',
                        unsafe_allow_html=True
                    )

                st.markdown("")
                st.markdown("**Job History**")
                history = get_job_history(jobs_df, int(row["customer_id"]))
                if not history.empty:
                    display_hist = history[["job_date", "service_type", "job_value", "is_emergency", "technician"]].copy()
                    display_hist["job_date"]     = display_hist["job_date"].dt.strftime("%Y-%m-%d")
                    display_hist["service_type"] = display_hist["service_type"].str.replace("_", " ").str.title()
                    display_hist["job_value"]    = display_hist["job_value"].apply(lambda x: f"${x:,.0f}")
                    display_hist["is_emergency"] = display_hist["is_emergency"].map({True: "⚠ Emergency", False: ""})
                    display_hist.columns = ["Date", "Service", "Value", "Emergency", "Tech"]
                    st.dataframe(display_hist, use_container_width=True, hide_index=True)

                # ── Opportunity Notes ───────────────────────────────────────
                st.markdown("")
                cid_int = int(row["customer_id"])
                existing_notes = get_opportunity_notes(cid_int)

                if existing_notes:
                    st.markdown("**Logged Opportunities**")
                    for n in existing_notes:
                        note_col, close_col = st.columns([6, 1])
                        with note_col:
                            ts = n["created_at"][:10]
                            st.markdown(
                                f'<div style="background:#fef9c3;border-left:3px solid #ca8a04;'
                                f'padding:8px 12px;border-radius:4px;font-size:0.85rem;margin-bottom:4px;">'
                                f'📋 <em>{n["note"]}</em> <span style="color:#9ca3af;">· {ts}</span></div>',
                                unsafe_allow_html=True
                            )
                        with close_col:
                            if st.button("✕", key=f"close_note_{n['id']}", help="Mark resolved"):
                                close_opportunity_note(n["id"])
                                st.rerun()

                if not existing_notes:
                    st.caption("No tech notes yet — add them in the **Tech Log** tab.")

            with right:
                st.markdown("**Outreach Message (SMS)**")
                st.markdown(f'<div class="sms-box">{sms_msg}</div>', unsafe_allow_html=True)
                st.caption(f"📱 {phone}  ·  {len(sms_msg)} chars")

                st.markdown("")
                if status == "pending":
                    btn_col1, btn_col2 = st.columns(2)
                    with btn_col1:
                        if st.button("Send", key=f"send_{row['customer_id']}", type="primary", use_container_width=True):
                            send_batch([{
                                "customer_id": int(row["customer_id"]),
                                "name": name,
                                "phone": phone,
                                "sms_message": sms_msg,
                            }], run_date=TODAY)
                            st.success("Sent!")
                            st.rerun()
                    with btn_col2:
                        if st.button("Skip", key=f"skip_{row['customer_id']}", use_container_width=True):
                            update_queue_status(TODAY, int(row["customer_id"]), "skipped")
                            st.rerun()
                else:
                    st.markdown(f'<span style="color:#6c757d;">✓ Message {status}</span>', unsafe_allow_html=True)

                # ── Pack before visit warning ───────────────────────────────
                stype_raw = str(row.get("last_service_type", ""))
                rt_suggestions = get_return_trip_suggestions(stype_raw)
                if rt_suggestions:
                    warn_parts = ", ".join(p["part_name"] for p in rt_suggestions[:3])
                    stype_label = stype_raw.replace("_", " ").title()
                    st.markdown(
                        f'<div style="background:#fff7ed;border-left:4px solid #ea580c;'
                        f'padding:8px 12px;border-radius:4px;font-size:0.85rem;margin-bottom:6px;">'
                        f'⚠ <strong>Pack before visit:</strong> Past {stype_label} jobs needed '
                        f'— {warn_parts}</div>',
                        unsafe_allow_html=True
                    )

                st.caption("Log parts and job notes in the **Tech Log** tab →")


# ══════════════════════════════════════════════════════════════════════════════
# TAB 2 — BUSINESS INTELLIGENCE
# ══════════════════════════════════════════════════════════════════════════════
with tab2:
    st.markdown("## 📊 Business Intelligence")
    st.caption(f"As of {AS_OF.strftime('%B %d, %Y')}  ·  Based on {len(jobs_df):,} jobs across {len(customers_df)} customers")

    # ── Derived datasets ────────────────────────────────────────────────────────
    jobs_ttm  = jobs_df[jobs_df["job_date"] >= AS_OF - pd.Timedelta(days=365)]
    jobs_30d  = jobs_df[jobs_df["job_date"] >= AS_OF - pd.Timedelta(days=30)]
    jobs_90d  = jobs_df[jobs_df["job_date"] >= AS_OF - pd.Timedelta(days=90)]

    # Prior-year TTM for YoY growth comparison
    jobs_prev_ttm = jobs_df[
        (jobs_df["job_date"] >= AS_OF - pd.Timedelta(days=730)) &
        (jobs_df["job_date"] <  AS_OF - pd.Timedelta(days=365))
    ]

    revenue_ttm      = jobs_ttm["job_value"].sum()
    revenue_prev_ttm = jobs_prev_ttm["job_value"].sum()
    revenue_30d      = jobs_30d["job_value"].sum()
    avg_job_val      = jobs_df["job_value"].mean()

    yoy_growth = (revenue_ttm - revenue_prev_ttm) / revenue_prev_ttm if revenue_prev_ttm > 0 else 0

    # Revenue per tech per working day (TTM, 3 licensed techs, ~250 days)
    rev_per_tech_day = revenue_ttm / (3 * 250)

    # ── Opportunity math ────────────────────────────────────────────────────────

    # Maintenance contract candidates (per CIM: zero contracts currently exist)
    GROSS_MARGIN   = 0.572   # per CIM P&L: $706K gross profit / $1.235M revenue
    CONTRACT_VAL   = 280     # avg RI annual HVAC/plumbing maintenance contract
    maint_types    = {"boiler_install", "boiler_repair", "steam_radiator",
                      "water_heater_install", "water_heater_repair"}
    maint_cids     = jobs_df[jobs_df["service_type"].isin(maint_types)]["customer_id"].unique()
    n_maint        = len(maint_cids)
    contract_arv   = n_maint * CONTRACT_VAL
    contract_25    = round(contract_arv * 0.25, -2)   # 25% conversion
    contract_ebitda = round(contract_25 * GROSS_MARGIN, -2)

    # Lapsed customer recovery
    last_job_by_cust = jobs_df.groupby("customer_id")["job_date"].max()
    lapsed_ids   = last_job_by_cust[last_job_by_cust < AS_OF - pd.Timedelta(days=365)].index
    n_lapsed     = len(lapsed_ids)
    lapsed_opp   = round(n_lapsed * 0.25 * avg_job_val, -2)

    # Emergency-to-repeat conversion
    emerg_cids = jobs_df[jobs_df["is_emergency"]]["customer_id"].unique()
    converted  = 0
    for cid in emerg_cids:
        cust_jobs   = jobs_df[jobs_df["customer_id"] == cid].sort_values("job_date")
        emerg_dates = cust_jobs[cust_jobs["is_emergency"]]["job_date"]
        for ed in emerg_dates:
            if not cust_jobs[
                (cust_jobs["job_date"] > ed) &
                (cust_jobs["job_date"] <= ed + pd.Timedelta(days=180)) &
                (~cust_jobs["is_emergency"])
            ].empty:
                converted += 1
                break
    emerg_rate       = converted / len(emerg_cids) if len(emerg_cids) > 0 else 0
    emerg_missed     = len(emerg_cids) - converted
    emerg_missed_val = round(emerg_missed * avg_job_val, -2)

    # Filtration re-introduction candidates
    filtration_types  = {"boiler_install", "water_heater_install"}
    filtration_cids   = jobs_df[jobs_df["service_type"].isin(filtration_types)]["customer_id"].unique()
    n_filtration      = len(filtration_cids)
    filtration_avg    = 1625   # midpoint of $850–2,400 range per service catalog
    filtration_opp    = round(n_filtration * 0.15 * filtration_avg, -2)

    # ── Section 1: Business Health KPIs ────────────────────────────────────────
    m1, m2, m3, m4 = st.columns(4)
    yoy_delta_str = f"{yoy_growth:+.1%} vs prior year"
    m1.metric("Revenue (TTM)", f"${revenue_ttm:,.0f}", yoy_delta_str)
    m2.metric("Avg Job Value",          f"${avg_job_val:,.0f}")
    m3.metric("Rev / Tech / Day (TTM)", f"${rev_per_tech_day:,.0f}",
              help="TTM revenue ÷ 3 licensed techs ÷ 250 working days")
    m4.metric("Jobs Last 30 Days",      len(jobs_30d))

    st.divider()

    # ── Section 2A: Hero card — Maintenance Contract Gap ───────────────────────
    st.markdown("### Revenue Opportunities")

    st.markdown(f"""
<div style="background:#f0fdf4;border:1px solid #86efac;border-left:6px solid #16a34a;
     border-radius:10px;padding:20px 28px;margin-bottom:16px;">
<div style="display:flex;align-items:flex-start;gap:32px;flex-wrap:wrap;">
  <div style="flex:1;min-width:200px;">
    <div style="font-size:0.75rem;font-weight:700;color:#15803d;letter-spacing:0.08em;text-transform:uppercase;">
      #1 Growth Lever — Per CIM Analysis
    </div>
    <div style="font-size:1.6rem;font-weight:700;margin-top:6px;">Maintenance Contract Gap</div>
    <div style="font-size:0.9rem;color:#374151;margin-top:4px;">
      <strong>Currently: $0 in recurring contract revenue.</strong> The CIM identifies this as
      the primary untapped growth opportunity — no formal maintenance program exists yet.
    </div>
  </div>
  <div style="display:flex;gap:24px;flex-wrap:wrap;">
    <div style="text-align:center;">
      <div style="font-size:2rem;font-weight:700;color:#15803d;">{n_maint}</div>
      <div style="font-size:0.78rem;color:#6b7280;">boiler &amp; water heater<br>customers eligible</div>
    </div>
    <div style="text-align:center;">
      <div style="font-size:2rem;font-weight:700;color:#15803d;">${contract_arv:,.0f}</div>
      <div style="font-size:0.78rem;color:#6b7280;">total addressable ARR<br>at ${CONTRACT_VAL}/yr each</div>
    </div>
    <div style="text-align:center;">
      <div style="font-size:2rem;font-weight:700;color:#15803d;">${contract_25:,.0f}</div>
      <div style="font-size:0.78rem;color:#6b7280;">new ARR at<br>25% conversion</div>
    </div>
    <div style="text-align:center;">
      <div style="font-size:2rem;font-weight:700;color:#15803d;">${contract_ebitda:,.0f}</div>
      <div style="font-size:0.78rem;color:#6b7280;">new EBITDA<br>at 57% gross margin</div>
    </div>
  </div>
</div>
<div style="margin-top:14px;font-size:0.82rem;color:#6b7280;border-top:1px solid #bbf7d0;padding-top:10px;">
  Each $280 contract = <strong>$160 EBITDA</strong> at 57% gross margin — no new headcount required.
  100 contracts = <strong>$16,000 new annual EBITDA</strong>. This engine surfaces the top candidates every week.
</div>
</div>
""", unsafe_allow_html=True)

    # ── Section 2B: Supporting opportunity cards ────────────────────────────────
    opp1, opp2, opp3 = st.columns(3)

    with opp1:
        st.markdown(f"""
<div class="opportunity-card">
<div class="insight-number">{n_lapsed}</div>
<div style="font-size:1rem;font-weight:600;margin-top:4px;">Lapsed Customers</div>
<div class="insight-label">Not seen in 12+ months</div>
<br>
<div style="font-size:1.4rem;font-weight:700;color:#16a34a;">${lapsed_opp:,.0f}</div>
<div class="insight-label">Recoverable at 25% re-engagement · avg ${avg_job_val:,.0f}/job</div>
<br>
<div style="font-size:0.82rem;color:#374151;">
Prior customers who went quiet. Outreach costs almost nothing — SMS is the only input. At 80% repeat rate, this business keeps customers: the ones here just need a nudge.
</div>
</div>
""", unsafe_allow_html=True)

    with opp2:
        card_class = "risk-card" if emerg_rate < 0.40 else "opportunity-card"
        rate_color = "#dc2626" if emerg_rate < 0.40 else "#16a34a"
        st.markdown(f"""
<div class="{card_class}">
<div class="insight-number" style="color:{rate_color};">{emerg_rate:.0%}</div>
<div style="font-size:1rem;font-weight:600;margin-top:4px;">Emergency → Repeat Rate</div>
<div class="insight-label">Emergency customers re-booked within 6 months</div>
<br>
<div style="font-size:1.4rem;font-weight:700;color:{rate_color};">{emerg_missed} not converted</div>
<div class="insight-label">≈ ${emerg_missed_val:,.0f} unrealized follow-up revenue</div>
<br>
<div style="font-size:0.82rem;color:#374151;">
Emergency customers have peak intent — they just experienced a painful failure. Low conversion means no systematic follow-up after the job closes. This tool fixes that.
</div>
</div>
""", unsafe_allow_html=True)

    with opp3:
        st.markdown(f"""
<div class="opportunity-card">
<div class="insight-number">{n_filtration}</div>
<div style="font-size:1rem;font-weight:600;margin-top:4px;">Filtration Re-Introduction</div>
<div class="insight-label">Boiler &amp; WH install customers — prime candidates</div>
<br>
<div style="font-size:1.4rem;font-weight:700;color:#16a34a;">${filtration_opp:,.0f}</div>
<div class="insight-label">At 15% take rate · avg ${filtration_avg:,}/install</div>
<br>
<div style="font-size:0.82rem;color:#374151;">
Per CIM: water filtration was dropped but is a natural upsell for Crown Boiler and water heater customers. Atlas Filtration installs average $850–2,400. Same visit, no new acquisition cost.
</div>
</div>
""", unsafe_allow_html=True)

    st.divider()

    # ── Section 3: Revenue Trend — 36 months with annotations ─────────────────
    st.markdown("### Revenue Trend — 36 Months")
    st.caption(
        "January is peak boiler season. Summer floor is $75–98K. "
        "Maintenance contracts create a base that doesn't evaporate in June."
    )

    jobs_df["month"] = jobs_df["job_date"].dt.to_period("M")
    monthly_rev = (
        jobs_df.groupby("month")["job_value"]
        .sum()
        .reset_index()
    )
    monthly_rev["month_str"] = monthly_rev["month"].astype(str)
    monthly_rev["month_dt"]  = pd.to_datetime(monthly_rev["month_str"])

    # Keep only last 36 months
    cutoff_36mo = AS_OF - pd.Timedelta(days=36 * 30)
    monthly_rev = monthly_rev[monthly_rev["month_dt"] >= cutoff_36mo]

    avg_monthly = monthly_rev["job_value"].mean()

    fig_trend = go.Figure()

    # Summer floor band ($75K–$98K range per CIM)
    fig_trend.add_hrect(
        y0=75_000, y1=98_000,
        fillcolor="#fef9c3", opacity=0.5, line_width=0,
        annotation_text="Summer floor: $75K–$98K", annotation_position="top right",
        annotation_font_size=11, annotation_font_color="#92400e",
    )

    fig_trend.add_trace(go.Scatter(
        x=monthly_rev["month_dt"],
        y=monthly_rev["job_value"],
        mode="lines+markers",
        line=dict(color="#2563eb", width=2),
        marker=dict(color="#1d4ed8", size=5),
        hovertemplate="%{x|%b %Y}: $%{y:,.0f}<extra></extra>",
    ))

    # Monthly average dashed line
    fig_trend.add_hline(
        y=avg_monthly,
        line_dash="dash", line_color="#9ca3af",
        annotation_text=f"Monthly avg: ${avg_monthly:,.0f}",
        annotation_position="bottom right",
        annotation_font_color="#6b7280",
    )

    # Annotate the January peak — find the highest January in the dataset
    jan_rows = monthly_rev[monthly_rev["month_dt"].dt.month == 1]
    if not jan_rows.empty:
        peak_jan = jan_rows.loc[jan_rows["job_value"].idxmax()]
        fig_trend.add_annotation(
            x=peak_jan["month_dt"],
            y=peak_jan["job_value"],
            text=f"${peak_jan['job_value']:,.0f}<br>peak boiler month",
            showarrow=True,
            arrowhead=2,
            arrowcolor="#16a34a",
            ax=0, ay=-45,
            font=dict(size=11, color="#15803d"),
            bgcolor="#f0fdf4",
            bordercolor="#86efac",
            borderwidth=1,
        )

    # Annotate the 2023 dip — lowest revenue month in 2023
    rows_2023 = monthly_rev[monthly_rev["month_dt"].dt.year == 2023]
    if not rows_2023.empty:
        trough_2023 = rows_2023.loc[rows_2023["job_value"].idxmin()]
        fig_trend.add_annotation(
            x=trough_2023["month_dt"],
            y=trough_2023["job_value"],
            text="2023 dip<br>−20% YoY",
            showarrow=True,
            arrowhead=2,
            arrowcolor="#dc2626",
            ax=40, ay=40,
            font=dict(size=11, color="#dc2626"),
            bgcolor="#fff1f2",
            bordercolor="#fca5a5",
            borderwidth=1,
        )

    fig_trend.update_layout(
        height=320,
        margin=dict(l=0, r=0, t=10, b=0),
        yaxis_tickprefix="$",
        yaxis_tickformat=",",
        plot_bgcolor="white",
        paper_bgcolor="white",
        xaxis=dict(showgrid=False),
        yaxis=dict(gridcolor="#f3f4f6"),
    )
    st.plotly_chart(fig_trend, use_container_width=True)

    st.divider()

    # ── Section 4: YoY Revenue Table + Service Mix ──────────────────────────────
    col_yoy, col_svc = st.columns([1, 1])

    with col_yoy:
        st.markdown("**Year-over-Year Revenue**")
        st.caption("Recovery from 2023 dip confirmed. TTM growth is accelerating.")

        jobs_df["year"] = jobs_df["job_date"].dt.year
        rev_by_year = jobs_df.groupby("year")["job_value"].sum()

        yoy_rows = []
        prior = None
        for yr in [2022, 2023, 2024]:
            rev = rev_by_year.get(yr, 0)
            if prior:
                delta = (rev - prior) / prior
                delta_str = f"{delta:+.1%}"
            else:
                delta_str = "—"
            yoy_rows.append({"Year": str(yr), "Revenue": f"${rev:,.0f}", "YoY": delta_str})
            prior = rev

        # TTM row
        prior_ttm_rev = revenue_prev_ttm
        ttm_delta = (revenue_ttm - prior_ttm_rev) / prior_ttm_rev if prior_ttm_rev > 0 else 0
        yoy_rows.append({
            "Year": f"TTM ({(AS_OF - pd.Timedelta(days=365)).strftime('%b %Y')}–{AS_OF.strftime('%b %Y')})",
            "Revenue": f"${revenue_ttm:,.0f}",
            "YoY": f"{ttm_delta:+.1%}",
        })

        yoy_df = pd.DataFrame(yoy_rows)
        st.dataframe(yoy_df, use_container_width=True, hide_index=True)

    with col_svc:
        st.markdown("**Revenue by Service Type (TTM)**")
        rev_by_svc = (
            jobs_ttm.groupby("service_type")["job_value"]
            .sum()
            .sort_values()
            .reset_index()
        )
        rev_by_svc["service_type"] = rev_by_svc["service_type"].str.replace("_", " ").str.title()
        fig_svc = px.bar(
            rev_by_svc,
            x="job_value",
            y="service_type",
            orientation="h",
            labels={"job_value": "Revenue ($)", "service_type": ""},
            color="job_value",
            color_continuous_scale=["#bfdbfe", "#1d4ed8"],
        )
        fig_svc.update_layout(
            height=320,
            margin=dict(l=0, r=0, t=10, b=0),
            xaxis_tickprefix="$",
            xaxis_tickformat=",",
            coloraxis_showscale=False,
            plot_bgcolor="white",
            paper_bgcolor="white",
            yaxis=dict(showgrid=False),
            xaxis=dict(gridcolor="#f3f4f6"),
        )
        st.plotly_chart(fig_svc, use_container_width=True)

    st.divider()

    # ── Section 5: Customer LTV + Tech Utilization ──────────────────────────────
    col_ltv, col_tech = st.columns([1, 1])

    with col_ltv:
        st.markdown("**Customer LTV by Segment**")
        st.caption("80% repeat rate (per CIM) means loyal customers carry most of the P&L.")
        cust_ltv = jobs_df.groupby("customer_id").agg(
            jobs=("job_id", "count"),
            total_spend=("job_value", "sum"),
        ).reset_index()
        cust_ltv["segment"] = pd.cut(
            cust_ltv["jobs"],
            bins=[0, 1, 3, 100],
            labels=["One-time (1 job)", "Growing (2–3 jobs)", "Loyal (4+ jobs)"]
        )
        ltv_summary = (
            cust_ltv.groupby("segment", observed=True)
            .agg(customers=("customer_id", "count"), revenue=("total_spend", "sum"))
            .reset_index()
        )
        ltv_summary["avg_ltv"]     = ltv_summary["revenue"] / ltv_summary["customers"]
        ltv_summary["revenue_pct"] = ltv_summary["revenue"] / ltv_summary["revenue"].sum()

        fig_ltv = px.bar(
            ltv_summary,
            x="segment",
            y="revenue",
            color="segment",
            labels={"segment": "", "revenue": "Total Revenue ($)"},
            color_discrete_sequence=["#bfdbfe", "#60a5fa", "#1d4ed8"],
            text=ltv_summary["revenue_pct"].apply(lambda x: f"{x:.0%} of revenue"),
        )
        fig_ltv.update_traces(textposition="outside")
        fig_ltv.update_layout(
            height=300,
            margin=dict(l=0, r=0, t=30, b=0),
            yaxis_tickprefix="$",
            yaxis_tickformat=",",
            showlegend=False,
            plot_bgcolor="white",
            paper_bgcolor="white",
            xaxis=dict(showgrid=False),
            yaxis=dict(gridcolor="#f3f4f6"),
        )
        st.plotly_chart(fig_ltv, use_container_width=True)

    with col_tech:
        st.markdown("**Technician Utilization (TTM)**")
        st.caption("Apprentice (Tech4) carries lower avg job value — intentional: installs go to licensed techs only.")
        tech_stats = (
            jobs_ttm.groupby("technician")
            .agg(
                Jobs=("job_id", "count"),
                Revenue=("job_value", "sum"),
                Avg_Job_Value=("job_value", "mean"),
                Emergency_Jobs=("is_emergency", "sum"),
            )
            .reset_index()
        )
        tech_stats["Emergency %"]   = (tech_stats["Emergency_Jobs"] / tech_stats["Jobs"] * 100).round(1).astype(str) + "%"
        tech_stats["Revenue"]       = tech_stats["Revenue"].apply(lambda x: f"${x:,.0f}")
        tech_stats["Avg Job Value"] = tech_stats["Avg_Job_Value"].apply(lambda x: f"${x:,.0f}")
        tech_stats = tech_stats.rename(columns={"technician": "Technician"})
        st.dataframe(
            tech_stats[["Technician", "Jobs", "Revenue", "Avg Job Value", "Emergency %"]],
            use_container_width=True,
            hide_index=True,
        )

    st.divider()

    # ── Section 6: Parts & Inventory Intelligence ──────────────────────────────
    import math
    parts_data = get_parts_analytics()
    if parts_data:
        st.markdown("### Parts & Inventory Intelligence")
        st.caption(
            "Logged by techs during visits — use this to keep the right parts on every truck. "
            "Fewer return trips = more revenue per day."
        )

        # Build reorder table
        # Estimate months of data from first/last logged_at spread
        from datetime import datetime as _dt
        all_dates = [p["first_seen"] for p in parts_data if p["first_seen"]]
        if all_dates:
            earliest = min(all_dates)
            months_of_data = max(1, (_dt.now() - _dt.fromisoformat(earliest[:19])).days / 30)
        else:
            months_of_data = 6

        reorder_rows = []
        for p in parts_data:
            avg_mo = round(p["total_uses"] / months_of_data, 1)
            suggested = math.ceil(avg_mo * 1.5)
            reorder_rows.append({
                "Part": p["part_name"],
                "Total Uses": p["total_uses"],
                "Total Qty": p["total_qty"],
                "Customers": p["unique_customers"],
                "Avg/Month": avg_mo,
                "Suggested Stock": suggested,
            })

        parts_df = pd.DataFrame(reorder_rows)
        st.dataframe(parts_df, use_container_width=True, hide_index=True)

        # Service type → parts correlation
        svc_parts = get_parts_by_service_type()
        if svc_parts:
            st.markdown("")
            st.markdown("**Most Common Parts by Service Type**")
            svc_df = pd.DataFrame(svc_parts)
            svc_df["service_type"] = svc_df["service_type"].str.replace("_", " ").str.title()
            svc_df.columns = ["Service Type", "Part", "Uses"]
            # Show top 2 parts per service type
            top_per_svc = svc_df.groupby("Service Type").head(2).reset_index(drop=True)
            st.dataframe(top_per_svc, use_container_width=True, hide_index=True)

        # ── Return Trip Cost ─────────────────────────────────────────────────────
        rt_data = get_return_trip_analytics()
        if rt_data:
            st.markdown("### Return Trip Cost")
            st.caption(
                "Jobs where the tech had to come back because a part wasn't on the truck. "
                "Each return trip = ~2 hrs lost capacity. Stocking the right parts fixes this."
            )

            rt_df = pd.DataFrame(rt_data)
            rt_df["service_type"] = rt_df["service_type"].str.replace("_", " ").str.title()
            rt_df.columns = ["Service Type", "Part That Was Missing", "Return Trips"]
            total_rt = int(rt_df["Return Trips"].sum())
            est_low  = total_rt * 200
            est_high = total_rt * 400

            rta, rtb = st.columns([2, 1])
            with rta:
                st.dataframe(rt_df, use_container_width=True, hide_index=True)
            with rtb:
                st.markdown(f"""
<div class="risk-card">
<div class="insight-number">{total_rt}</div>
<div style="font-size:1rem;font-weight:600;margin-top:4px;">Return Trips Logged</div>
<br>
<div style="font-size:1.4rem;font-weight:700;color:#dc2626;">${est_low:,}–${est_high:,}</div>
<div class="insight-label">estimated lost capacity<br>(2 hrs × field labor rate)</div>
<br>
<div style="font-size:0.82rem;color:#374151;">
Each return trip displaces one new job. The "Pack before visit" alert in the queue card warns techs before they leave — using this exact data.
</div>
</div>
""", unsafe_allow_html=True)
        st.divider()

    # ── Section 7: Open Opportunity Notes ──────────────────────────────────────
    open_opps = get_all_open_opportunities()
    if open_opps:
        n_opps = len(open_opps)
        st.markdown(f"### Logged Opportunities ({n_opps} open)")
        st.caption("Observations logged by techs during visits. These auto-personalize the next outreach SMS.")
        opp_df = pd.DataFrame(open_opps)
        opp_df = opp_df.merge(
            customers_df[["customer_id", "name", "city"]],
            on="customer_id", how="left"
        )
        display_opps = opp_df[["name", "city", "note", "created_at"]].copy()
        display_opps["created_at"] = display_opps["created_at"].str[:10]
        display_opps.columns = ["Customer", "City", "Opportunity Note", "Logged"]
        st.dataframe(display_opps, use_container_width=True, hide_index=True)
        st.divider()

    # ── Section 7: AI Weekly Summary ───────────────────────────────────────────
    st.markdown("### Weekly Priorities")
    st.caption("AI-generated summary based on your actual data. Refreshes with each weekly queue run.")

    outreach_stats = get_outreach_stats()
    queue_size     = len(get_queue_for_week(TODAY))

    top_service = (
        jobs_30d.groupby("service_type")["job_value"].sum().idxmax()
        if not jobs_30d.empty else "N/A"
    )
    busiest_day_series = (
        jobs_ttm.copy()
        .assign(weekday=lambda d: d["job_date"].dt.day_name())
        .groupby("weekday")["job_id"].count()
    )
    busiest_day = busiest_day_series.idxmax() if not busiest_day_series.empty else "N/A"

    repeat_rate = (
        (jobs_90d.groupby("customer_id")["job_id"].count() >= 2).mean()
        if not jobs_90d.empty else 0
    )

    if "weekly_summary" not in st.session_state:
        st.session_state.weekly_summary = None

    col_summary, col_btn = st.columns([5, 1])
    with col_btn:
        if st.button("Refresh", key="refresh_summary", use_container_width=True):
            st.session_state.weekly_summary = None

    if st.session_state.weekly_summary is None:
        with st.spinner("Generating summary..."):
            try:
                st.session_state.weekly_summary = draft_weekly_summary({
                    "queue_size":            queue_size,
                    "sent_this_week":        outreach_stats["sent_this_month"],
                    "estimated_opportunity": lapsed_opp + contract_25,
                    "top_service":           top_service.replace("_", " ").title(),
                    "repeat_rate":           repeat_rate,
                    "busiest_day":           busiest_day,
                    "revenue_30d":           revenue_30d,
                    "n_lapsed":              n_lapsed,
                    "emerg_conversion":      f"{emerg_rate:.0%}",
                })
            except Exception as e:
                st.session_state.weekly_summary = (
                    f"(Summary unavailable — check GOOGLE_API_KEY)\n\nError: {e}"
                )

    with col_summary:
        for line in st.session_state.weekly_summary.strip().split("\n"):
            if line.strip():
                st.markdown(line)


# ══════════════════════════════════════════════════════════════════════════════
# TAB 3 — TECH LOG
# ══════════════════════════════════════════════════════════════════════════════
with tab3:
    st.markdown("## 🔧 Tech Log")
    st.caption("Log what happened on a job. 2 minutes. Feeds the outreach queue automatically.")

    # ── Customer select ─────────────────────────────────────────────────────────
    cust_options = (
        customers_df[["customer_id", "name", "city"]]
        .sort_values("name")
        .apply(lambda r: (int(r["customer_id"]), f"{r['name']} — {r['city']}"), axis=1)
        .tolist()
    )
    cust_ids   = [c[0] for c in cust_options]
    cust_labels = [c[1] for c in cust_options]

    selected_label = st.selectbox(
        "Customer",
        options=cust_labels,
        index=0,
        placeholder="Search by name…",
    )
    selected_cid = cust_ids[cust_labels.index(selected_label)]

    # Pull last known service type for this customer as default
    cust_last_job = jobs_df[jobs_df["customer_id"] == selected_cid].sort_values("job_date")
    default_stype = cust_last_job.iloc[-1]["service_type"] if not cust_last_job.empty else ""

    SERVICE_TYPE_OPTIONS = [
        "boiler_repair", "boiler_install",
        "water_heater_repair", "water_heater_install",
        "steam_radiator", "emergency_leak",
        "drain_cleaning", "pipe_repair",
        "fixture_repair", "fixture_install",
    ]
    default_idx = SERVICE_TYPE_OPTIONS.index(default_stype) if default_stype in SERVICE_TYPE_OPTIONS else 0

    stype_selected = st.selectbox(
        "Service type",
        options=SERVICE_TYPE_OPTIONS,
        index=default_idx,
        format_func=lambda x: x.replace("_", " ").title(),
    )

    st.divider()

    # ── Two columns: opportunity note | parts ───────────────────────────────────
    tl_left, tl_right = st.columns([1, 1])

    with tl_left:
        st.markdown("**What did you observe?**")
        st.caption("Anything worth flagging for a follow-up — equipment age, customer question, upsell opportunity.")

        tech_note = st.text_area(
            "Tech note",
            placeholder="e.g. Water heater looks original, ~2003 install. Customer asked about replacement cost.",
            key="tech_note_input",
            label_visibility="collapsed",
            height=120,
        )
        if st.button("Save Note", key="save_tech_note", type="primary"):
            if tech_note.strip():
                add_opportunity_note(selected_cid, tech_note.strip())
                st.success("Note saved — will auto-personalize next outreach SMS.")
                st.rerun()
            else:
                st.warning("Write something first.")

        # Show existing notes for this customer
        existing_tech_notes = get_opportunity_notes(selected_cid)
        if existing_tech_notes:
            st.markdown("")
            st.markdown("**Previously logged for this customer:**")
            for n in existing_tech_notes:
                nc, xc = st.columns([6, 1])
                with nc:
                    st.markdown(
                        f'<div style="background:#fef9c3;border-left:3px solid #ca8a04;'
                        f'padding:8px 12px;border-radius:4px;font-size:0.85rem;margin-bottom:4px;">'
                        f'📋 <em>{n["note"]}</em> <span style="color:#9ca3af;">· {n["created_at"][:10]}</span></div>',
                        unsafe_allow_html=True
                    )
                with xc:
                    if st.button("✕", key=f"tl_close_{n['id']}", help="Mark resolved"):
                        close_opportunity_note(n["id"])
                        st.rerun()

    with tl_right:
        st.markdown("**Parts used**")
        st.caption("Log each part. Check the box if you had to make a return trip because it wasn't on the truck.")

        tp1, tp2 = st.columns([3, 1])
        with tp1:
            tl_part_name = st.text_input(
                "Part name",
                placeholder="e.g. Pressure relief valve",
                key="tl_part_name",
                label_visibility="collapsed",
            )
        with tp2:
            tl_part_qty = st.number_input(
                "Qty", min_value=1, max_value=20, value=1,
                key="tl_part_qty",
                label_visibility="collapsed",
            )

        tl_return_trip = st.checkbox(
            "Had to make a return trip — part wasn't on the truck",
            key="tl_return_trip",
        )

        if st.button("Log Part", key="tl_log_part", type="primary"):
            if tl_part_name.strip():
                log_part(
                    customer_id=selected_cid,
                    part_name=tl_part_name.strip(),
                    quantity=int(tl_part_qty),
                    service_type=stype_selected,
                    return_trip=tl_return_trip,
                )
                msg = f"Logged: {tl_part_qty}× {tl_part_name.strip()}"
                if tl_return_trip:
                    msg += " — return trip flagged"
                st.success(msg)
                st.rerun()
            else:
                st.warning("Enter a part name.")

        # Show parts logged for this customer
        existing_tl_parts = get_parts_for_customer(selected_cid)
        if existing_tl_parts:
            st.markdown("")
            st.markdown("**Parts logged for this customer:**")
            parts_disp = [
                {
                    "Part": p["part_name"],
                    "Qty": p["quantity"],
                    "Return Trip": "⚠ Yes" if p.get("return_trip") else "",
                    "Logged": p["logged_at"][:10],
                }
                for p in existing_tl_parts
            ]
            st.dataframe(pd.DataFrame(parts_disp), use_container_width=True, hide_index=True)
