"""Vehicle status transitions. Use the existing downtime and wallet ledgers."""
from datetime import date, datetime, time
from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text, func, inspect, select, text
from sqlalchemy.orm import Session

from fleetai.models import Car, Downtime, DriverDebt, DriverWalletTransaction
from fleetai.finance import moscow_now
from .data import RETIRED_CODES

STATUSES = {"working": "Работает", "free": "Свободна", "repair": "На ремонте",
            "accident": "После ДТП", "idle": "Временно не эксплуатируется",
            "sold": "Выведена из парка"}
meta = MetaData()
events = Table("dashboard_vehicle_status", meta,
    Column("id", Integer, primary_key=True),
    Column("car_code", String(32), nullable=False, index=True),
    Column("operation_key", String(64), nullable=False, unique=True),
    Column("recorded_at", DateTime, nullable=False),
    Column("effective_date", String(10), nullable=False),
    Column("old_status", String(100), nullable=False),
    Column("new_status", String(100), nullable=False),
    Column("old_driver", String(300), nullable=False),
    Column("detached", Integer, nullable=False),
    Column("paused", Integer, nullable=False),
    Column("balance", Integer, nullable=False),
    Column("deposit", Integer, nullable=False),
    Column("debt_created", Integer, nullable=False),
    Column("actor", String(80), nullable=False),
    Column("comment", Text, nullable=False))

def list_events(engine, code):
    if not inspect(engine).has_table(events.name):
        return []
    with engine.connect() as conn:
        rows = conn.execute(select(events).where(events.c.car_code == code)
                            .order_by(events.c.id.desc()).limit(100)).mappings().all()
        return [{**{k: v for k, v in r.items() if k != "operation_key"},
                 "recorded_at": r["recorded_at"].isoformat()} for r in rows]

def change(engine, payload, key, actor):
    from fleetai.auth import lock_driver_assignment, revoke_driver_access
    from fleetai.routes import _sync_daily_rent, _set_auto_rent_enabled
    code = str(payload.get("car_code") or "").strip()
    status = str(payload.get("status") or "")
    detach = payload.get("detach") in (True, "yes")
    pause = payload.get("pause") in (True, "yes")
    comment = str(payload.get("comment") or "").strip()[:1000]
    now = moscow_now().replace(tzinfo=None)
    try:
        day = date.fromisoformat(str(payload.get("effective_date") or ""))
    except ValueError:
        return 400, {"ok": False, "message": "Укажите дату изменения статуса"}
    if not code or code in RETIRED_CODES or status not in STATUSES or day > now.date():
        return 400, {"ok": False, "message": "Проверьте машину, статус и дату"}
    if status != "working" and not pause:
        return 400, {"ok": False, "message": "Для нерабочего статуса остановите аренду"}
    if status == "working" and (pause or detach):
        return 400, {"ok": False, "message": "Для возврата в работу выберите возобновление без снятия водителя"}
    meta.create_all(engine, checkfirst=True)
    with Session(engine) as s:
        if lock_driver_assignment(s, code) is None:
            return 404, {"ok": False, "message": "Машина не найдена"}
        car = s.query(Car).filter(func.trim(Car.code) == code).one_or_none()
        if car is None:
            return 404, {"ok": False, "message": "Машина не найдена"}
        prior = s.execute(select(events).where(events.c.operation_key == key)).mappings().first()
        if prior:
            if prior["car_code"] != code:
                return 409, {"ok": False, "message": "Ключ операции уже использован"}
            return 200, {"ok": True, "message": "Изменение уже сохранено"}
        last = s.execute(select(events).where(events.c.car_code == code)
                         .order_by(events.c.id.desc()).limit(1)).mappings().first()
        if last and day.isoformat() < last["effective_date"]:
            return 409, {"ok": False, "message": "Дата раньше последнего изменения статуса"}
        old_status, driver = car.status or "", (car.driver or "").strip()
        active = s.query(Downtime).filter(func.trim(Downtime.car_code) == code,
                                         Downtime.end_date.is_(None)).all()
        # Do not silently overwrite an existing repair/downtime from the old site.
        owned = [r for r in active if (r.comment or "").startswith("[DASHBOARD_STATUS]")]
        foreign = [r for r in active if r not in owned]
        if not pause and foreign:
            return 409, {"ok": False, "message": "Сначала закройте существующий простой в FleetAI"}
        if any(r.start_date and r.start_date.date() > day for r in owned):
            return 409, {"ok": False, "message": "Дата раньше начала открытого простоя"}
        # Reject changes requiring a historical financial correction rather than
        # silently charging/refunding the wrong rental period.
        if day < now.date() and driver:
            return 409, {"ok": False, "message": "Для действующей аренды задняя дата требует сверки баланса; выберите сегодняшнюю дату"}
        if pause:
            if not owned:
                s.add(Downtime(car_code=car.code, start_date=datetime.combine(day, time.min),
                               reason=STATUSES[status], comment="[DASHBOARD_STATUS] " + comment,
                               active=1, days=0))
            # The existing sync skips the open downtime from its first day.
            s.flush()
            if driver:
                _sync_daily_rent(s, car, commit=False)
                # If today's rent was already posted, append an auditable credit.
                # Never remove the original ledger transaction.
                charge = s.query(DriverWalletTransaction).filter(
                    func.trim(DriverWalletTransaction.car_code) == code,
                    DriverWalletTransaction.driver_name == driver,
                    DriverWalletTransaction.transaction_type == "daily_rent",
                    DriverWalletTransaction.comment == "DAILY_RENT:" + day.isoformat(),
                    DriverWalletTransaction.amount < 0).all()
                for row in charge:
                    marker = "STATUS_RENT_REVERSAL:" + str(row.id)
                    if not s.query(DriverWalletTransaction.id).filter(
                        func.trim(DriverWalletTransaction.car_code) == code,
                        DriverWalletTransaction.comment == marker).first():
                        s.add(DriverWalletTransaction(car_code=car.code, driver_name=driver,
                            amount=-row.amount, transaction_type="correction", source="dashboard",
                            comment=marker, date=now))
                s.flush()
            _set_auto_rent_enabled(s, car.code, False, commit=False)
        else:
            for row in owned:
                row.end_date = datetime.combine(day, time.min)
                row.days = (day - row.start_date.date()).days
                row.active = 0
            _set_auto_rent_enabled(s, car.code, bool(driver), commit=False)
        balance = int(s.query(func.coalesce(func.sum(DriverWalletTransaction.amount), 0))
                      .filter(func.trim(DriverWalletTransaction.car_code) == code).scalar() or 0)
        deposit, debt = int(car.driver_deposit or 0), 0
        if detach and driver:
            if balance > 0 or deposit > 0:
                return 409, {"ok": False, "message": "Есть аванс или залог. Сначала согласуйте и проведите окончательный расчёт с водителем; деньги автоматически не списываются."}
            if balance < 0:
                debt = -balance
                s.add(DriverDebt(driver_name=driver, car_code=car.code, original_amount=debt,
                                 paid_amount=0, balance=debt, status="open",
                                 reason="Закрытие аренды при снятии водителя", comment=comment))
                s.add(DriverWalletTransaction(car_code=car.code, driver_name=driver, amount=debt,
                    transaction_type="driver_change_balance", source="dashboard",
                    comment="STATUS_DETACH:" + key, date=now))
            revoke_driver_access(s, car.code)
            for table in ("driver_telegram_bindings", "driver_telegram_links"):
                if inspect(s.connection()).has_table(table):
                    s.execute(text("DELETE FROM " + table + " WHERE TRIM(car_code) = :code"), {"code": code})
            car.driver = ""
            car.last_payment_date = ""
            car.next_payment_date = ""
            car.payment_notifications = 0
            car.driver_deposit = 0
        car.status = STATUSES[status]
        s.execute(events.insert().values(car_code=code, operation_key=key,
            recorded_at=now, effective_date=day.isoformat(), old_status=old_status,
            new_status=car.status, old_driver=driver, detached=int(detach and bool(driver)),
            paused=int(pause), balance=balance, deposit=deposit, debt_created=debt,
            actor=str(actor or "")[:80], comment=comment))
        s.commit()
        return 200, {"ok": True, "message": "Статус сохранён" + (f". Долг {driver}: {debt} ₽" if debt else "")}
