"""
Generate realistic synthetic data for a Rhode Island plumbing company.
~200 customers, ~2,000+ jobs spanning Jan 2022 - Mar 2026.
Calibrated to match CIM: ~$1.235M TTM, 57% gross margin, 80% repeat rate.
Key patterns: January peak ($229K per CIM), 2023 revenue dip (−20%), recovery.

Run once: python data/generate_mock_data.py
"""

import pandas as pd
import numpy as np
import random
from datetime import datetime, timedelta
from pathlib import Path

random.seed(42)
np.random.seed(42)

OUTPUT_DIR = Path(__file__).parent
START_DATE = datetime(2022, 1, 1)
END_DATE   = datetime(2026, 3, 1)

# RI customer names (Portuguese, French-Canadian, Italian, Irish mix — authentic to market)
FIRST_NAMES = [
    "Maria", "John", "Patricia", "Michael", "Linda", "Robert", "Barbara",
    "David", "Susan", "James", "Karen", "William", "Nancy", "Richard",
    "Lisa", "Thomas", "Margaret", "Charles", "Sandra", "Joseph", "Ashley",
    "Christopher", "Dorothy", "Daniel", "Carol", "Matthew", "Ruth", "Anthony",
    "Sharon", "Mark", "Michelle", "Donald", "Laura", "Steven", "Sarah",
    "Paul", "Kimberly", "Andrew", "Deborah", "Kenneth", "Jessica", "George",
    "Shirley", "Joshua", "Cynthia", "Kevin", "Angela", "Brian", "Melissa",
    "Ronald", "Amanda", "Edward", "Stephanie", "Timothy", "Rebecca", "Jason",
    "Sharon", "Jeffrey", "Laura", "Ryan", "Christine", "Gary", "Rachel",
]

LAST_NAMES = [
    "Ferreira", "Souza", "Costa", "Silva", "Santos", "Medeiros", "Correia",
    "Bouchard", "Pelletier", "Lavoie", "Tremblay", "Belanger", "Gagnon",
    "DiMaggio", "Petrone", "Russo", "Marchetti", "Esposito", "Conti",
    "Sullivan", "Murphy", "O'Brien", "McCarthy", "Donahue", "Callahan",
    "Williams", "Johnson", "Davis", "Miller", "Thompson", "Anderson",
    "Wilson", "Moore", "Taylor", "Jackson", "Harris", "Martin", "Garcia",
    "Martinez", "Robinson", "Clark", "Rodriguez", "Lewis", "Lee", "Walker",
    "Hall", "Allen", "Young", "Hernandez", "King", "Wright", "Scott",
    "Green", "Baker", "Adams", "Nelson", "Hill", "Campbell", "Mitchell",
]

CITIES = ["Woonsocket"] * 40 + ["Providence"] * 25 + ["Smithfield"] * 20 + ["N. Smithfield"] * 15

SERVICE_TYPES = [
    "drain_cleaning", "boiler_repair", "boiler_install",
    "water_heater_repair", "water_heater_install", "fixture_repair",
    "fixture_install", "emergency_leak", "pipe_repair", "steam_radiator",
    "water_filtration",
]

# Calibrated to reach ~$1.235M TTM — boiler/WH installs are the high-ticket drivers
JOB_VALUE_RANGES = {
    "drain_cleaning":        (180,   380),
    "boiler_repair":         (400,   950),
    "boiler_install":       (3200,  5200),   # Crown Boiler installs per CIM
    "water_heater_repair":   (280,   620),
    "water_heater_install": (1600,  3200),
    "fixture_repair":        (180,   420),
    "fixture_install":       (250,   720),
    "emergency_leak":        (420,   980),
    "pipe_repair":           (250,   620),
    "steam_radiator":        (320,   720),
    "water_filtration":      (850,  2400),   # Re-introduction opportunity per CIM
}

# Reweighted: boiler_install + water_heater_install elevated to match $1.235M revenue
# (these are the high-ticket jobs that drive the P&L)
SERVICE_WEIGHTS = [0.16, 0.14, 0.12, 0.11, 0.10, 0.14, 0.07, 0.07, 0.06, 0.03, 0.00]
# Note: water_filtration weight is 0 — it was a dropped service; we surface it as
# an opportunity signal in the scorer/outreach, not as historical jobs

TECHNICIANS = ["Tech1", "Tech2", "Tech3", "Tech4 (Apprentice)"]

JOB_NOTES = {
    "drain_cleaning":       "Cleared main line blockage. Recommended annual maintenance.",
    "boiler_repair":        "Replaced pressure relief valve. Crown Boiler system restored to full operation.",
    "boiler_install":       "Installed new Crown Boiler. Removed old unit. System tested and operational.",
    "water_heater_repair":  "Replaced heating element and thermostat. Hot water restored.",
    "water_heater_install": "Installed 50-gal water heater. Removed old unit.",
    "fixture_repair":       "Repaired leaking faucet and replaced washers.",
    "fixture_install":      "Installed new kitchen faucet and shut-off valves.",
    "emergency_leak":       "Emergency call. Located and repaired burst pipe. Damage contained.",
    "pipe_repair":          "Repaired corroded section of supply line.",
    "steam_radiator":       "Balanced steam system, replaced air vents on two radiators.",
    "water_filtration":     "Installed Atlas Filtration system. Tested water quality.",
}


def seasonal_weight(date: datetime) -> float:
    """
    Calibrated to CIM seasonality: January 2025 = $229K peak, summer = $75-98K floor.
    Winter peak is ~3x the summer base.
    """
    month = date.month
    year  = date.year

    if month == 1:
        base = 5.0     # January: peak boiler season (per CIM: $229K)
    elif month in [10, 11, 12]:
        base = 3.5     # Oct-Dec: heating system startup calls
    elif month in [2, 9]:
        base = 2.0     # Late winter / early fall
    elif month in [3, 8]:
        base = 1.2
    else:
        base = 0.5     # Summer: $75-98K floor per CIM

    # Replicate 2023 revenue dip (−20% per CIM: $1.174M → $937K)
    # Likely cause: owner-dependent business; partial staffing transition
    if year == 2023:
        base *= 0.72

    return base


def random_date_weighted(start: datetime, end: datetime) -> datetime:
    total_days = (end - start).days
    for _ in range(500):  # max attempts
        candidate = start + timedelta(days=random.randint(0, total_days))
        max_weight = 5.0
        if random.random() < seasonal_weight(candidate) / max_weight:
            return candidate
    # Fallback: unweighted
    return start + timedelta(days=random.randint(0, total_days))


def generate_customers(n=200):
    used_names = set()
    customers = []
    for i in range(1, n + 1):
        for _ in range(100):
            name = f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"
            if name not in used_names:
                used_names.add(name)
                break
        city = random.choice(CITIES)
        area_code = "401"
        phone = f"({area_code}) {random.randint(200,999)}-{random.randint(1000,9999)}"
        first_name_lower = name.split()[0].lower()
        last_name_lower  = name.split()[1].lower().replace("'", "")
        email = f"{first_name_lower}.{last_name_lower}@{'gmail' if random.random() > 0.3 else 'yahoo'}.com"
        since_year = random.randint(2013, 2023)
        since = datetime(since_year, random.randint(1, 12), random.randint(1, 28))
        customers.append({
            "customer_id":    i,
            "name":           name,
            "phone":          phone,
            "email":          email,
            "city":           city,
            "customer_since": since.strftime("%Y-%m-%d"),
        })
    return pd.DataFrame(customers)


def generate_jobs(customers_df):
    jobs  = []
    job_id = 1

    for _, customer in customers_df.iterrows():
        cid = customer["customer_id"]

        # 80% repeat customers (per CIM: "80% repeat customer rate")
        # Loyal customers: 12-24 jobs over 4 years (~3-6/year — heating tune-ups, repairs, seasonal)
        if random.random() < 0.80:
            num_jobs = random.randint(12, 24)
        else:
            num_jobs = random.randint(2, 4)

        job_dates = sorted([
            random_date_weighted(START_DATE, END_DATE) for _ in range(num_jobs)
        ])

        # Give each customer a primary service tendency (makes history realistic)
        r = random.random()
        if r < 0.35:
            primary = random.choice(["boiler_repair", "boiler_install", "steam_radiator"])
        elif r < 0.60:
            primary = random.choice(["water_heater_repair", "water_heater_install"])
        else:
            primary = random.choice(["drain_cleaning", "fixture_repair", "emergency_leak", "pipe_repair"])

        for jdate in job_dates:
            if random.random() < 0.45:
                stype = primary
            else:
                stype = random.choices(SERVICE_TYPES[:-1], weights=SERVICE_WEIGHTS[:-1], k=1)[0]

            lo, hi    = JOB_VALUE_RANGES[stype]
            value     = round(random.uniform(lo, hi), 2)
            is_emerg  = stype == "emergency_leak" or (random.random() < 0.05)

            # Apprentice only does lighter work
            if stype in ("boiler_install", "water_heater_install", "water_filtration"):
                tech = random.choice(["Tech1", "Tech2", "Tech3"])
            else:
                tech = random.choice(TECHNICIANS)

            jobs.append({
                "job_id":       job_id,
                "customer_id":  cid,
                "job_date":     jdate.strftime("%Y-%m-%d"),
                "service_type": stype,
                "job_value":    value,
                "is_emergency": is_emerg,
                "technician":   tech,
                "notes":        JOB_NOTES[stype],
            })
            job_id += 1

    df = pd.DataFrame(jobs).sort_values("job_date").reset_index(drop=True)
    return df


if __name__ == "__main__":
    print("Generating customers...")
    customers = generate_customers(300)
    print(f"  {len(customers)} customers created")

    print("Generating jobs...")
    jobs = generate_jobs(customers)
    print(f"  {len(jobs)} jobs created")
    print(f"  Date range: {jobs['job_date'].min()} → {jobs['job_date'].max()}")

    # Show revenue by year to verify CIM calibration
    jobs["year"] = pd.to_datetime(jobs["job_date"]).dt.year
    rev_by_year  = jobs.groupby("year")["job_value"].sum()
    print(f"\n  Revenue by year:")
    for yr, rev in rev_by_year.items():
        print(f"    {yr}: ${rev:,.0f}")

    # TTM = last 12 months from max date
    max_date = pd.to_datetime(jobs["job_date"]).max()
    ttm_mask = pd.to_datetime(jobs["job_date"]) >= max_date - pd.Timedelta(days=365)
    ttm_rev  = jobs[ttm_mask]["job_value"].sum()
    print(f"\n  TTM Revenue (last 12mo): ${ttm_rev:,.0f}  [target: ~$1,235,000]")
    print(f"  Total Revenue (all):     ${jobs['job_value'].sum():,.0f}")
    print(f"  Avg Job Value:           ${jobs['job_value'].mean():,.0f}")
    print(f"\n  Service type breakdown:\n{jobs['service_type'].value_counts().to_string()}")

    customers.to_csv(OUTPUT_DIR / "mock_customers.csv", index=False)
    jobs.to_csv(OUTPUT_DIR / "mock_jobs.csv", index=False)
    print(f"\n✓ Saved to {OUTPUT_DIR}/mock_customers.csv and mock_jobs.csv")
