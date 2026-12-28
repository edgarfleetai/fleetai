"""Read-only data access for the FleetAI 4.0 dashboard.

Every query here is a SELECT. On PostgreSQL the connection itself is opened
with default_transaction_read_only=on, and production should additionally use
a database role that only has SELECT privileges (see docs/DASHBOARD.md).
"""
import re

from sqlalchemy import create_engine, text

INVESTORS = (("илья", "ilya"), ("равшан", "ravshan"), ("марк", "mark"))

# Findings confirmed by the owner or by comparing Wialon with the database
# (docs/current-system-audit.md). Shown as "Сверка" notes; never applied to data.
KNOWN_NOTES = {
    "665": "Бывшая 119. В базе осталась старая запись 119 — в дашборде она скрыта, объединить в базе. Прежняя 665 теперь ездит как 267 (Х267СО716) — её в базе FleetAI нет.",
    "621": "В Wialon номер «А621СУ», в базе «т621су» — одна из записей с ошибкой.",
}


# Earlier plates of the same physical car (owner, 2026-11-14).
PLATE_HISTORY = {"665": ["В119ЕН716"], "267": ["С665ХК716"]}
# Cars the owner drives himself (not rented out).
PERSONAL_USE = {"267"}


def make_engine(url):
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    connect_args = {}
    if url.startswith("postgresql"):
        connect_args["options"] = "-c default_transaction_read_only=on"
    return create_engine(url, future=True, pool_pre_ping=True, pool_size=3, max_overflow=2,
                         connect_args=connect_args) if url.startswith("postgresql") else \
        create_engine(url, future=True)


def owner_key(owner_type, investor_name):
    name = (investor_name or "").strip().casefold()
    for needle, key in INVESTORS:
        if needle in name:
            return key
    return "park"


def car_status(status, driver):
    s = (status or "").strip().casefold()
    if "ремонт" in s:
        return "repair"
    if driver and "работ" in s:
        return "rented"
    if s == "свободна" or "работ" in s or "прост" in s or not s:
        return "free"
    return "notready"


def _rub(n):
    return f"{int(n):,}".replace(",", " ")


def map_car(row):
    code = str(row["code"]).strip()
    driver = (row["driver"] or "").strip()
    owner = owner_key(row["owner_type"], row["investor_name"])
    notes = []
    if code in KNOWN_NOTES:
        notes.append(KNOWN_NOTES[code])
    if owner != "park" and (row["owner_type"] or "") != "investor":
        notes.append(f"В базе тип «{row['owner_type'] or 'own'}», но указан инвестор «{row['investor_name']}» — исправить тип в базе.")
    weekly, daily = int(row["weekly_payment"] or 0), int(row["daily_rent"] or 0)
    if weekly > 0:
        terms, rate = "Недельная", f"{_rub(weekly)} ₽/нед"
    elif daily > 0:
        terms, rate = "Суточная", f"{_rub(daily)} ₽/сут"
    else:
        terms, rate = "—", "—"
    status = car_status(row["status"], driver)
    if code in PERSONAL_USE and not driver:
        status = "personal"
    plate = (row["plate"] or "").strip().upper() or code
    return {
        "id": "V-" + code, "code": code, "plate": plate,
        "model": " ".join(x for x in ((row["brand"] or "").strip(), (row["model"] or "").strip()) if x) or "—",
        "year": row["year"], "owner": owner, "investor_name": row["investor_name"] or "",
        "investor_percent": int(row["investor_percent"] or 0),
        "status": status, "status_raw": row["status"] or "",
        "driver": ("D-" + code) if driver else None, "driver_name": driver,
        "terms": terms, "rate": rate,
        "deposit": int(row["driver_deposit"] or 0) * 100,   # kopecks
        "balance": None,                                     # wallet is not connected yet
        "mileage": int(row["current_mileage"] or 0),
        "plates": PLATE_HISTORY.get(code, []) + [plate], "flag": " ".join(notes) or None,
        "why": None if status != "notready" else (row["status"] or "Не готова"),
    }


CARS_SQL = text("""
    SELECT code, brand, model, plate, year, status, driver, owner_type, investor_name,
           investor_percent, weekly_payment, daily_rent, driver_deposit, current_mileage
    FROM cars ORDER BY code
""")


# Old database records of cars that now drive under another code (owner, 2026-11-14).
# They are hidden from the fleet and counts; the database itself is not changed.
RETIRED_CODES = {"119": "665"}

# Cars that are in the fleet but not yet in the FleetAI database (owner, 2026-11-14).
# Shown with status "nodata" until the record is added in FleetAI; never written anywhere.
MISSING_CARS = (
    {"code": "267", "plate": "Х267СО716", "model": "Kia",
     "note": "Машина в парке, но её нет в базе FleetAI: добавьте её в FleetAI, чтобы появились водитель, тариф и деньги. Бывшая 665."},
)
# Wialon unit names with a known typo -> real car code.
UNIT_NAME_FIXES = {"167": "267"}


def load_fleet(engine):
    with engine.connect() as conn:
        rows = conn.execute(CARS_SQL).mappings().all()
    cars = [map_car(r) for r in rows if str(r["code"]).strip() not in RETIRED_CODES]
    have = {c["code"] for c in cars}
    for m in MISSING_CARS:
        if m["code"] not in have:
            cars.append({"id": "V-" + m["code"], "code": m["code"], "plate": m["plate"], "model": m["model"],
                         "year": None, "owner": "park", "investor_name": "", "investor_percent": 0,
                         "status": "nodata", "status_raw": "нет в базе FleetAI", "driver": None,
                         "driver_name": "", "terms": "—", "rate": "—", "deposit": 0, "balance": None,
                         "mileage": 0, "plates": ["С665ХК716", m["plate"]], "flag": m["note"],
                         "why": "Нет в базе FleetAI", "in_db": False})
    cars.sort(key=lambda c: c["code"])
    drivers = [{"id": c["driver"], "name": c["driver_name"], "phone": "", "tg": False,
                "stage": "rent", "car": c["id"]} for c in cars if c["driver"]]
    return {"cars": cars, "drivers": drivers}


def find_owner(engine, username):
    with engine.connect() as conn:
        row = conn.execute(text("SELECT username, password_hash FROM auth_owners WHERE username = :u"),
                           {"u": username}).mappings().first()
    return dict(row) if row else None


def match_units_to_cars(units, cars):
    """Attach a car code to each Wialon unit when the 3-digit code is in its name."""
    codes = {c["code"] for c in cars}
    out = []
    for u in units:
        digits = [UNIT_NAME_FIXES.get(d, d) for d in re.findall(r"\d{3}", u.get("name") or "")]
        found = [d for d in digits if d in codes and d != "716"]
        out.append(dict(u, car_code=found[0] if found else None))
    return out
