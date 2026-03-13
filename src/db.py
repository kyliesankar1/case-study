"""
SQLite database for tracking outreach queue, sent messages, and responses.
Persists state across Streamlit sessions.
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "outreach.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create tables if they don't exist."""
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS weekly_queue (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                run_date        TEXT NOT NULL,
                customer_id     INTEGER NOT NULL,
                priority_score  REAL NOT NULL,
                sms_message     TEXT,
                status          TEXT DEFAULT 'pending',
                created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(run_date, customer_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS outreach_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                run_date    TEXT NOT NULL,
                sent_at     TEXT DEFAULT CURRENT_TIMESTAMP,
                message     TEXT,
                channel     TEXT DEFAULT 'sms',
                status      TEXT DEFAULT 'sent'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS opportunity_notes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                note        TEXT NOT NULL,
                created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
                status      TEXT DEFAULT 'open'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS parts_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id  INTEGER NOT NULL,
                service_type TEXT,
                part_name    TEXT NOT NULL,
                quantity     INTEGER DEFAULT 1,
                return_trip  INTEGER DEFAULT 0,
                logged_at    TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migration: add return_trip column to existing DBs that predate this feature
        try:
            conn.execute("ALTER TABLE parts_log ADD COLUMN return_trip INTEGER DEFAULT 0")
        except Exception:
            pass  # Column already exists
        conn.commit()


def get_queue_for_week(run_date: str) -> list[dict]:
    """Return all queue entries for a given run date."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM weekly_queue WHERE run_date = ? ORDER BY priority_score DESC",
            (run_date,)
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_queue_entry(run_date: str, customer_id: int, priority_score: float, sms_message: str):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO weekly_queue (run_date, customer_id, priority_score, sms_message)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(run_date, customer_id) DO UPDATE SET
                priority_score = excluded.priority_score,
                sms_message    = excluded.sms_message
        """, (run_date, customer_id, priority_score, sms_message))
        conn.commit()


def update_queue_status(run_date: str, customer_id: int, status: str):
    with get_conn() as conn:
        conn.execute(
            "UPDATE weekly_queue SET status = ? WHERE run_date = ? AND customer_id = ?",
            (status, run_date, customer_id)
        )
        conn.commit()


def log_outreach(customer_id: int, run_date: str, message: str, channel: str = "sms"):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO outreach_log (customer_id, run_date, message, channel) VALUES (?, ?, ?, ?)",
            (customer_id, run_date, message, channel)
        )
        conn.commit()


def get_recently_contacted(days: int = 60) -> set[int]:
    """Return customer_ids contacted within the last N days."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT customer_id FROM outreach_log WHERE sent_at >= date('now', ?)",
            (f"-{days} days",)
        ).fetchall()
    return {r["customer_id"] for r in rows}


def add_opportunity_note(customer_id: int, note: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO opportunity_notes (customer_id, note) VALUES (?, ?)",
            (customer_id, note)
        )
        conn.commit()


def get_opportunity_notes(customer_id: int) -> list[dict]:
    """Return all open opportunity notes for a customer, newest first."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM opportunity_notes WHERE customer_id = ? AND status = 'open' ORDER BY created_at DESC",
            (customer_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def close_opportunity_note(note_id: int):
    with get_conn() as conn:
        conn.execute(
            "UPDATE opportunity_notes SET status = 'closed' WHERE id = ?",
            (note_id,)
        )
        conn.commit()


def get_customers_with_open_notes() -> set[int]:
    """Return customer_ids that have at least one open opportunity note."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT customer_id FROM opportunity_notes WHERE status = 'open'"
        ).fetchall()
    return {r["customer_id"] for r in rows}


def get_all_open_opportunities() -> list[dict]:
    """For the dashboard: all open notes with customer_id."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM opportunity_notes WHERE status = 'open' ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_outreach_stats() -> dict:
    """Aggregate stats for the manager dashboard."""
    with get_conn() as conn:
        total_sent = conn.execute(
            "SELECT COUNT(*) as n FROM outreach_log"
        ).fetchone()["n"]
        this_month = conn.execute(
            "SELECT COUNT(*) as n FROM outreach_log WHERE sent_at >= date('now', 'start of month')"
        ).fetchone()["n"]
        responded = conn.execute(
            "SELECT COUNT(*) as n FROM outreach_log WHERE status = 'responded'"
        ).fetchone()["n"]
    return {
        "total_sent": total_sent,
        "sent_this_month": this_month,
        "responded": responded,
    }


# ── Parts tracking ─────────────────────────────────────────────────────────────

def log_part(customer_id: int, part_name: str, quantity: int, service_type: str = "", return_trip: bool = False):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO parts_log (customer_id, service_type, part_name, quantity, return_trip) VALUES (?, ?, ?, ?, ?)",
            (customer_id, service_type, part_name.strip(), max(1, quantity), int(return_trip))
        )
        conn.commit()


def get_parts_for_customer(customer_id: int) -> list[dict]:
    """Return all parts logged for a customer, newest first."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT part_name, quantity, service_type, return_trip, logged_at FROM parts_log "
            "WHERE customer_id = ? ORDER BY logged_at DESC",
            (customer_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_return_trip_suggestions(service_type: str) -> list[dict]:
    """
    Return parts that caused return trips for a given service type, sorted by frequency.
    Used to show a 'Pack before visit' warning in the queue card.
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT part_name, COUNT(*) AS times
            FROM parts_log
            WHERE return_trip = 1 AND service_type = ?
            GROUP BY part_name
            ORDER BY times DESC
        """, (service_type,)).fetchall()
    return [dict(r) for r in rows]


def get_return_trip_analytics() -> list[dict]:
    """
    Aggregate return trip incidents by service type and part for Tab 2 dashboard.
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT
                COALESCE(service_type, 'Unknown') AS service_type,
                part_name,
                COUNT(*) AS return_trips
            FROM parts_log
            WHERE return_trip = 1
            GROUP BY service_type, part_name
            ORDER BY return_trips DESC
        """).fetchall()
    return [dict(r) for r in rows]


def get_parts_analytics() -> list[dict]:
    """
    Aggregate parts usage: total uses, total quantity, unique customers, earliest/latest log.
    Returns list of dicts sorted by total_uses descending.
    """
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT
                part_name,
                SUM(quantity)                       AS total_qty,
                COUNT(*)                            AS total_uses,
                COUNT(DISTINCT customer_id)         AS unique_customers,
                MIN(logged_at)                      AS first_seen,
                MAX(logged_at)                      AS last_seen
            FROM parts_log
            GROUP BY part_name
            ORDER BY total_uses DESC
        """).fetchall()
    return [dict(r) for r in rows]


def get_parts_by_service_type() -> list[dict]:
    """Which parts are most commonly used per service type."""
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT
                service_type,
                part_name,
                COUNT(*) AS uses
            FROM parts_log
            WHERE service_type IS NOT NULL AND service_type != ''
            GROUP BY service_type, part_name
            ORDER BY service_type, uses DESC
        """).fetchall()
    return [dict(r) for r in rows]


def seed_demo_parts():
    """
    Pre-seed realistic parts data so the analytics section is populated on first demo run.
    Only runs if parts_log is empty.
    """
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) as n FROM parts_log").fetchone()["n"]
    if count > 0:
        return  # Already seeded

    # Realistic plumbing parts tied to service types and a spread of customer_ids
    demo_parts = [
        # Boiler repairs
        (12, "boiler_repair",        "Pressure relief valve",     1),
        (12, "boiler_repair",        "Pressure relief valve",     1),
        (23, "boiler_repair",        "Circulator pump",           1),
        (45, "boiler_repair",        "Pressure relief valve",     1),
        (67, "boiler_repair",        "Expansion tank",            1),
        (89, "boiler_repair",        "Pressure relief valve",     2),
        (101,"boiler_repair",        "Circulator pump",           1),
        (34, "boiler_repair",        "Zone valve",                1),
        # Boiler installs
        (15, "boiler_install",       "Crown Boiler CWI-5",        1),
        (28, "boiler_install",       "Crown Boiler CWI-3",        1),
        (56, "boiler_install",       "Backflow preventer",        1),
        (78, "boiler_install",       "Pressure gauge",            1),
        # Water heater repairs
        (19, "water_heater_repair",  "Heating element (upper)",   1),
        (19, "water_heater_repair",  "Thermostat",                1),
        (33, "water_heater_repair",  "Heating element (lower)",   1),
        (55, "water_heater_repair",  "Anode rod",                 1),
        (72, "water_heater_repair",  "Heating element (upper)",   1),
        (88, "water_heater_repair",  "Thermostat",                1),
        (104,"water_heater_repair",  "Anode rod",                 1),
        # Water heater installs
        (21, "water_heater_install", "50-gal water heater",       1),
        (43, "water_heater_install", "50-gal water heater",       1),
        (65, "water_heater_install", "Expansion tank",            1),
        (87, "water_heater_install", "Pressure reducing valve",   1),
        # Drain cleaning
        (11, "drain_cleaning",       "Bio-Clean drain treatment", 1),
        (29, "drain_cleaning",       "Bio-Clean drain treatment", 2),
        (47, "drain_cleaning",       "Bio-Clean drain treatment", 1),
        # Emergency leaks
        (14, "emergency_leak",       "SharkBite push-to-connect", 3),
        (36, "emergency_leak",       "SharkBite push-to-connect", 2),
        (58, "emergency_leak",       "Copper coupling 3/4\"",     4),
        (80, "emergency_leak",       "SharkBite push-to-connect", 2),
        # Steam radiator
        (17, "steam_radiator",       "Air vent (Maid-O-Mist)",    2),
        (39, "steam_radiator",       "Air vent (Maid-O-Mist)",    4),
        (61, "steam_radiator",       "Steam trap",                1),
        (83, "steam_radiator",       "Air vent (Maid-O-Mist)",    3),
        # Fixture repairs
        (22, "fixture_repair",       "Cartridge (Moen 1225)",     1),
        (44, "fixture_repair",       "Cartridge (Moen 1225)",     1),
        (66, "fixture_repair",       "Seat washer kit",           1),
        (110,"fixture_repair",       "Cartridge (Moen 1225)",     1),
    ]

    with get_conn() as conn:
        conn.executemany(
            "INSERT INTO parts_log (customer_id, service_type, part_name, quantity) VALUES (?, ?, ?, ?)",
            demo_parts
        )
        # Seed realistic return-trip incidents — techs who had to come back for a missing part
        return_trips = [
            # Boiler repair: pressure relief valves and expansion tanks are frequently missed
            (23, "boiler_repair",        "Pressure relief valve",   1, 1),
            (67, "boiler_repair",        "Expansion tank",          1, 1),
            (101,"boiler_repair",        "Pressure relief valve",   1, 1),
            (34, "boiler_repair",        "Expansion tank",          1, 1),
            # Water heater: upper heating element is the most-missed part
            (33, "water_heater_repair",  "Heating element (upper)", 1, 1),
            (72, "water_heater_repair",  "Heating element (upper)", 1, 1),
            (88, "water_heater_repair",  "Thermostat",              1, 1),
            # Emergency leak: fittings run out mid-job
            (36, "emergency_leak",       "SharkBite push-to-connect", 2, 1),
            (80, "emergency_leak",       "Copper coupling 3/4\"",     2, 1),
        ]
        conn.executemany(
            "INSERT INTO parts_log (customer_id, service_type, part_name, quantity, return_trip) VALUES (?, ?, ?, ?, ?)",
            return_trips
        )
        conn.commit()
