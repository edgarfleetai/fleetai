"""Daily rent accrual for every car with a driver (owner's decision, 17.11.2026).

The old FleetAI writes daily rent only from its nightly cron (cars in
auto_rent_vehicle_settings) or when a dispatcher top-up runs; the cron stopped
around 05.11, so wallets of several cars stopped going down. The dashboard now
calls the same FleetAI function, _sync_daily_rent: one entry per calendar day,
downtime days written as 0, missed days caught up, safe to repeat. Each car is
processed under its row lock so two dashboard workers never charge a day twice.
No Telegram messages are sent.
"""
import threading
from datetime import date, datetime, timedelta

from sqlalchemy import func

from .data import RETIRED_CODES

_lock = threading.Lock()
# Days charged before this were never promised a refund: the owner fixes them by hand.
REFUND_FROM = date(2026, 12, 28)


def refund_downtime(s, car):
    """Downtime entered after the rent was charged: give the day back (and take it
    again if that downtime record is later removed). -> (days refunded, rubles)"""
    from fleetai.models import DriverWalletTransaction as Tx
    from fleetai.routes import overlap_downtime_days
    code = car.code.strip()
    mine = s.query(Tx).filter(func.trim(Tx.car_code) == code)
    # A balance stated by the owner, or a driver change, settles everything before it.
    settled = mine.filter((Tx.source == "balance_set") | (Tx.transaction_type == "driver_change_balance")) \
        .with_entities(func.max(Tx.id)).scalar() or 0
    days, rubles = 0, 0
    for charge in mine.filter(Tx.transaction_type == "daily_rent", Tx.amount < 0, Tx.id > settled,
                              Tx.driver_name == car.driver).all():
        try:
            day = date.fromisoformat((charge.comment or "").split(":", 1)[1])
        except (IndexError, ValueError):
            continue
        if day < REFUND_FROM:
            continue
        key = f"downtime:{day.isoformat()}"
        given = sum(int(x.amount or 0) for x in mine.filter(Tx.external_id == key, Tx.id > charge.id).all())
        due = -int(charge.amount) if overlap_downtime_days(s, code, day, day + timedelta(days=1)) else 0
        if due == given:
            continue
        s.add(Tx(car_code=car.code, driver_name=car.driver, amount=due - given, transaction_type="correction",
                 source="downtime_refund", external_id=key, date=datetime.now(),
                 comment=("Возврат аренды за простой " if due > given else "Аренда снова начислена за ")
                         + day.strftime("%d.%m.%Y")))
        s.flush()
        days += 1 if due > given else -1
        rubles += due - given
    return days, rubles


def accrue_all(write_engine=None):
    """-> [{"car", "driver", "charged", "downtime"}] for cars where something was written."""
    from fleetai import db as fleet_db
    from fleetai.auth import lock_driver_assignment
    from fleetai.models import Car
    from fleetai.routes import _sync_daily_rent, effective_daily_rent
    out = []
    with _lock:
        with fleet_db.Session() as s:
            codes = [str(c[0]) for c in s.query(Car.code).filter(func.coalesce(Car.driver, "") != "").all()]
        for code in codes:
            if code.strip() in RETIRED_CODES:
                continue
            with fleet_db.Session() as s:
                try:
                    lock_driver_assignment(s, code)                 # row lock: one writer per car
                    car = s.query(Car).filter(Car.code == code).first()
                    if not car or not (car.driver or "").strip() or int(effective_daily_rent(car) or 0) <= 0:
                        s.rollback()
                        continue
                    driver, daily = (car.driver or "").strip(), int(effective_daily_rent(car) or 0)
                    r = _sync_daily_rent(s, car, commit=False)
                    s.flush()
                    refunded, rubles = refund_downtime(s, car)
                    s.commit()
                except Exception:
                    s.rollback()
                    raise
                if r.get("charged") or r.get("skipped_downtime") or rubles:
                    out.append({"car": code.strip(), "driver": driver, "daily": daily,
                                "charged": int(r.get("charged") or 0), "downtime": int(r.get("skipped_downtime") or 0),
                                "refunded": refunded, "refund_sum": rubles})
    return out
