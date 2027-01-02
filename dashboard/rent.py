"""Rent and contracts for the dashboard. Read-only.

Rent due, overdue periods and separate debts are computed by the old FleetAI's
own read-only functions (calculate_driver_payment, driver_debt_summary). The
old site also runs _sync_daily_rent (it writes daily accruals) before showing a
wallet; the dashboard never does, so the wallet is "as of the last accrual
made by FleetAI".
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import re

from sqlalchemy import func, inspect, text
from sqlalchemy.orm import Session

from fleetai.models import Car, DriverWalletTransaction, DriverDebt, Operation
from fleetai.routes import calculate_driver_payment, driver_debt_summary, effective_daily_rent

from .data import RETIRED_CODES

KOP = 100


def _iso(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return str(v or "")


def advance_status(wallet, daily, weekly):
    """Coverage of the next seven days from the remaining rental wallet,
    independent of calendar-week receipts. Values are whole rubles."""
    target = int(weekly or 0) or int(daily or 0)*7
    if target <= 0:
        return {"status": "unknown", "target": 0, "missing": 0}
    balance = int(wallet or 0)
    return {"status": "paid" if balance >= target else "partial" if balance > 0 else "unpaid",
            "target": target*KOP, "missing": max(target-balance,0)*KOP}


def rent_overview(engine):
    out = []
    with Session(engine) as s:
        cars = [c for c in s.query(Car).order_by(Car.code).all()
                if str(c.code).strip() not in RETIRED_CODES]
        for car in cars:
            code = str(car.code).strip()
            wallet = s.query(func.coalesce(func.sum(DriverWalletTransaction.amount), 0)).filter(
                func.trim(DriverWalletTransaction.car_code) == code).scalar() or 0
            calc = calculate_driver_payment(s, car) if (car.driver or "").strip() else {}
            # This is the current assignment view, not the historical debt ledger.
            # Former drivers' debt records remain unchanged in the separate ledger.
            driver_key = (car.driver or "").strip().casefold()
            debts = [{"driver_name": d.driver_name, "balance": d.balance, "reason": d.reason,
                      "created_at": _iso(d.created_at)} for d in s.query(DriverDebt).filter(
                          func.trim(DriverDebt.car_code) == code, DriverDebt.balance > 0).all()
                     if driver_key and (d.driver_name or "").strip().casefold() == driver_key
                     and not (d.reason or "").strip().casefold().startswith((
                         "остаток кошелька при смене водителя", "закрытие аренды при снятии водителя"))]
            last = s.query(DriverWalletTransaction).filter(
                func.trim(DriverWalletTransaction.car_code) == code).order_by(
                DriverWalletTransaction.date.desc(), DriverWalletTransaction.id.desc()).limit(8).all()
            debt_total = sum(int(d.get("balance") or 0) for d in debts)
            accrued = s.query(func.max(DriverWalletTransaction.date)).filter(
                func.trim(DriverWalletTransaction.car_code) == code,
                DriverWalletTransaction.transaction_type == "daily_rent").scalar()
            out.append({
                "code": code, "driver": (car.driver or "").strip(), "status": car.status or "",
                "daily_rent": int(effective_daily_rent(car) or 0) * KOP,
                "weekly_payment": int(car.weekly_payment or 0) * KOP,
                "deposit": int(car.driver_deposit or 0) * KOP,
                "wallet": int(wallet) * KOP,
                "advance": advance_status(wallet, effective_daily_rent(car), car.weekly_payment),
                "amount_due": int(calc.get("amount_due") or 0) * KOP,
                "overdue_total": int(calc.get("overdue_total") or 0) * KOP,
                "overdue_days": int(calc.get("overdue_days") or 0),
                "is_overdue": bool(calc.get("is_overdue")),
                "next_payment_date": calc.get("next_payment_date") or "",
                "period_start": _iso(calc.get("period_start")), "period_end": _iso(calc.get("period_end")),
                "debt_total": debt_total * KOP,
                "accrued_to": accrued.date().isoformat() if accrued else "",
                "debts": [{"driver": d.get("driver_name") or "", "amount": int(d.get("balance") or 0) * KOP, "reason": d.get("reason") or "",
                           "created_at": d.get("created_at") or ""} for d in debts],
                "transactions": [{"date": _iso(t.date), "amount": int(t.amount or 0) * KOP,
                                  "type": t.transaction_type or "", "comment": (t.comment or "")[:160]} for t in last],
            })
    return {"rentals": out}


def weekly_payments(engine, offset=0, today=None):
    """Booked rental receipts, not wallet movements. A wallet credit of an
    existing receipt must not count twice. Dates follow the Moscow work week."""
    offset = int(offset)
    if not -104 <= offset <= 0:
        raise ValueError("Неделя вне доступного диапазона")
    today = today or datetime.now(ZoneInfo("Europe/Moscow")).date()
    start = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
    end = start + timedelta(days=7)
    by_car = {}
    with Session(engine) as s:
        rows = s.query(Operation).filter(
            Operation.type == "income", Operation.date >= datetime.combine(start, datetime.min.time()),
            Operation.date < datetime.combine(end, datetime.min.time())
        ).order_by(Operation.date, Operation.id).all()
        for op in rows:
            code = str(op.car_code or "").strip()
            raw = (op.raw_message or "").lower()
            desc = (op.description or "").lower()
            category = (op.category or "").strip().lower()
            if not code or re.search(r"залог|депозит|вознаграждение|продаж|страхов", raw + " " + desc):
                continue
            explicit = category == "аренда"
            legacy = category in ("", "доход") and bool(re.search(r"\bполучил[аи]?\b", raw))
            if not (explicit or legacy):
                continue
            amount = int(op.amount or 0) * KOP
            if not amount:
                continue
            row = by_car.setdefault(code, {"code": code, "paid": 0, "legacy": 0, "payments": []})
            row["paid"] += amount
            if legacy:
                row["legacy"] += amount
            row["payments"].append({"date": _iso(op.date), "amount": amount,
                                    "description": op.description or "", "legacy": legacy})
    return {"start": start.isoformat(), "end": (end-timedelta(days=1)).isoformat(),
            "offset": offset, "rows": list(by_car.values())}


CONTRACT_COLUMNS = ("id", "car_code", "status", "driver_name", "daily_rent", "deposit",
                    "rental_start_date", "signed_at", "created_at", "updated_at")


def contracts(engine):
    """Contract list without passport data, phone or PDF."""
    if not inspect(engine).has_table("driver_contracts"):
        return {"contracts": []}
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT " + ", ".join(CONTRACT_COLUMNS) + " FROM driver_contracts "
            "ORDER BY created_at DESC LIMIT 300")).mappings().all()
    return {"contracts": [{
        "id": str(r["id"]), "car": str(r["car_code"] or "").strip(), "status": r["status"] or "",
        "driver": r["driver_name"] or "", "daily_rent": int(r["daily_rent"] or 0) * KOP,
        "deposit": int(r["deposit"] or 0) * KOP, "start": r["rental_start_date"] or "",
        "signed_at": _iso(r["signed_at"]), "created_at": _iso(r["created_at"]),
    } for r in rows]}
