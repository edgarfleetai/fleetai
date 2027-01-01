"""Read-only repair, downtime and maintenance alert rules."""
from collections import defaultdict
from datetime import date, datetime
from hashlib import sha256
from math import isfinite
import re
from zoneinfo import ZoneInfo

from sqlalchemy import func, inspect, select

from fleetai.models import Downtime

from .data import RETIRED_CODES
from .service import OIL_INTERVAL_KM, OIL_WARN_BEFORE_KM
from .vehicle_status import events

MSK = ZoneInfo("Europe/Moscow")
REPEAT_PART_DAYS = 30
MAX_UNPLANNED_DOWNTIME_DAYS = 2


def _text(value):
    return str(value or "").strip()


def _normalize(value):
    return " ".join(_text(value).casefold().replace("ё", "е").split())


def _day(value):
    """Stored naive datetimes are Moscow wall time."""
    if isinstance(value, datetime):
        return value.astimezone(MSK).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(MSK).date() if dt.tzinfo else dt.date()
    except (TypeError, ValueError):
        return None


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
        return v if isfinite(v) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _km(value):
    return f"{round(value):,}".replace(",", " ")


def _money(kopecks):
    return f"{kopecks / 100:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00") + " ₽"


def _removed(status):
    return any(s in _normalize(status) for s in (
        "выведена из парка", "выведен из парка", "продан", "списан", "утилизирован",
    )) or _normalize(status) in ("sold", "retired")


def _working(row):
    return _normalize(row.get("status")) in ("работает", "working") and bool(_text(row.get("driver")))


def _paused(status):
    status = _normalize(status)
    return any(s in status for s in ("ремонт", "дтп", "просто", "не эксплуат", "авария")) or status in (
        "repair", "idle", "accident",
    )


def _alert(ident, code, severity, title, detail, *, href="#repairs", driver=False):
    a = {"id": ident, "group": "repairs", "car": code, "severity": severity, "title": title,
         "detail": detail, "href": href}
    if driver:
        a["driver"] = True
    return a


def _oil_alerts(cars, service_data, today, blocked):
    # Reuse the mileage source evaluation of service.overview, not an unrelated
    # odometer subtraction or age guess. No distance => no due alert.
    out = []
    seen = set()
    for row in (service_data or {}).get("cars", []):
        code = _text(row.get("code"))
        if code not in cars or code in seen:
            continue
        seen.add(code)
        oil = row.get("oil") or {}
        since, interval = _number(oil.get("since_km")), _number(oil.get("interval_km"))
        if interval is None:
            interval = OIL_INTERVAL_KM
        if since is None or since < 0 or interval <= 0 or oil.get("status") not in ("soon", "overdue"):
            continue
        last = _day(oil.get("date"))
        if last and last > today:
            continue
        source = _text(oil.get("how"))
        if not source:
            continue  # unknown/unsupported readings are not an oil deadline
        remaining = interval - since
        if remaining > OIL_WARN_BEFORE_KM:
            continue
        overdue = remaining < 0
        detail = f"После замены пройдено {_km(since)} из {_km(interval)} км; источник: {source}."
        if last:
            detail += f" Последняя запись: {last.strftime('%d.%m.%Y')}."
        if overdue:
            title = f"{code}: срок замены масла превышен на {_km(-remaining)} км"
        elif remaining == 0:
            title = f"{code}: пора менять масло"
        else:
            title = f"{code}: замена масла через {_km(remaining)} км"
        out.append(_alert(
            f"repairs:oil:{code}", code, "critical" if remaining <= 0 else "warning",
            title, detail, href="#repairs",
            driver=_working(cars[code]) and code not in blocked,
        ))
    return out


def _read_pauses(engine, cars, today):
    """Read only the open downtime register and newest status event for each car."""
    opened, latest = {}, {}
    if engine is None or not cars:
        return opened, latest
    with engine.connect() as conn:
        inspector = inspect(conn)
        if inspector.has_table(Downtime.__tablename__):
            t = Downtime.__table__
            rows = conn.execute(select(t.c.car_code, t.c.start_date, t.c.reason)
                                .where(t.c.end_date.is_(None), func.trim(t.c.car_code).in_(list(cars)))
                                .order_by(t.c.id.desc())).mappings()
            for row in rows:
                code, start = _text(row["car_code"]), _day(row["start_date"])
                if code not in opened and start and start <= today:
                    opened[code] = {"start": start, "reason": _text(row["reason"])}
        if inspector.has_table(events.name):
            max_ids = select(func.max(events.c.id)).where(events.c.car_code.in_(list(cars))).group_by(events.c.car_code)
            rows = conn.execute(select(events.c.car_code, events.c.new_status, events.c.effective_date,
                                       events.c.paused).where(events.c.id.in_(max_ids))).mappings()
            for row in rows:
                start = _day(row["effective_date"])
                if start and start <= today:
                    latest[_text(row["car_code"])] = {"start": start, "status": _text(row["new_status"]),
                                                     "paused": bool(row["paused"])}
    return opened, latest


def _repair_deadline(deadlines, code, start):
    candidates = []
    for row in deadlines or []:
        if _text(row.get("car")) != code or _normalize(row.get("kind")) != "repair":
            continue
        due = _day(row.get("due_date"))
        if due and (start is None or due >= start):
            candidates.append(due)
    # A repair can have several tasks; the earliest pending date matters.
    return min(candidates) if candidates else None


def _downtime_alerts(cars, opened, latest, deadlines, today):
    out = []
    for code, car in cars.items():
        status = _text(car.get("status"))
        open_row = opened.get(code)
        event = latest.get(code)
        if not _paused(status):
            # A working car with an unclosed downtime needs reconciliation,
            # not a false claim of lost rent. Free cars are covered separately.
            if _normalize(status) in ("работает", "working") and open_row:
                age = (today - open_row["start"]).days
                if age >= MAX_UNPLANNED_DOWNTIME_DAYS:
                    out.append(_alert(
                        f"repairs:pause-conflict:{code}", code, "warning",
                        f"{code}: статус работы и простой расходятся",
                        f"В реестре не закрыт простой с {open_row['start'].strftime('%d.%m.%Y')}. "
                        "Проверьте фактический статус машины; доход и срок простоя не оценены.",
                        href="#cars"))
            continue

        start = open_row["start"] if open_row else None
        # A non-working state may change from idle to repair while the same
        # downtime remains open. Use the transition for the current stage.
        if event and event["paused"] and _normalize(event["status"]) == _normalize(status):
            if start is None or event["start"] > start:
                start = event["start"]
        due = _repair_deadline(deadlines, code, start)
        elapsed = (today - start).days if start else None
        if due and due > today:
            continue
        if due:
            past = (today - due).days
            severity = "critical" if past else "warning"
            title = f"{code}: ремонт просрочен на {past} дн." if past else f"{code}: сегодня срок окончания ремонта"
            detail = f"Плановая дата: {due.strftime('%d.%m.%Y')}."
        elif elapsed is None:
            title = f"{code}: у простоя нет подтверждённой даты начала"
            detail = "Уточните дату начала и плановый срок возврата машины в работу."
            severity = "warning"
        elif elapsed >= MAX_UNPLANNED_DOWNTIME_DAYS:
            title = f"{code}: машина не работает уже {elapsed} дн."
            detail = "Плановая дата возврата в работу не указана; уточните срок."
            severity = "warning"
        else:
            continue
        if elapsed is not None:
            detail += f" Статус «{status}» с {start.strftime('%d.%m.%Y')} ({elapsed} полных дн.)."
            daily = _number(car.get("daily_rent"))
            if not daily or daily <= 0:
                weekly = _number(car.get("weekly_payment"))
                daily = weekly / 7 if weekly and weekly > 0 else None
            if daily and elapsed > 0:
                detail += (f" Потенциальная аренда за этот срок: около {_money(round(daily * elapsed))} "
                           "(оценка по текущему тарифу, не фактический убыток).")
        out.append(_alert(f"repairs:downtime:{code}", code, severity, title, detail, href="#cars"))
    return out


def _repeat_alerts(cars, repairs_data, today):
    groups = defaultdict(dict)
    for row in (repairs_data or {}).get("parts", []):
        code, name = _text(row.get("car")), _text(row.get("name"))
        pos = _normalize(row.get("position"))
        key = _normalize(name)
        day = _day(row.get("date"))
        if code not in cars or not key or not day or day > today:
            continue
        # Consumables and routine services have separate mileage/TO rules.
        if re.search(r"масл|фильтр|жидкост|антифриз|омыва", key):
            continue
        # Historical removed parts were once installed. Stock-only entries
        # should not be treated as an installation.
        if re.search(r"склад|заказан|не установлен|ожида", _normalize(row.get("status"))):
            continue
        groups[(code, key, pos)][day] = (name, _text(row.get("position")))

    out = []
    for (code, key, pos), entries in sorted(groups.items()):
        dates = sorted(entries)
        if len(dates) < 2:
            continue
        recent, prior = dates[-1], dates[-2]
        gap = (recent - prior).days
        if gap > REPEAT_PART_DAYS or (today - recent).days > REPEAT_PART_DAYS:
            continue
        name, position = entries[recent]
        if position:
            title = f"{code}: повторная установка детали «{name}»"
            detail = f"Позиция: {position}. Вторая запись через {gap} дн. Проверьте причину повторной установки."
        else:
            title = f"{code}: повторная запись детали «{name}»"
            detail = f"Две записи с интервалом {gap} дн.; позиция не указана. Возможно, это разные детали или записи одного ремонта."
        detail += f" Даты: {prior.strftime('%d.%m.%Y')} и {recent.strftime('%d.%m.%Y')}."
        token = sha256(f"{key}|{pos}".encode()).hexdigest()[:16]
        out.append(_alert(f"repairs:part:{code}:{token}:{recent.isoformat()}", code, "warning", title, detail))
    return out


def collect(engine, rentals, service_data, repairs_data, deadlines, now):
    """Return actionable repair alerts without changing the fleet, balances or records."""
    today = _day(now)
    if today is None:
        return []
    cars = {_text(r.get("code")): r for r in rentals or [] if _text(r.get("code"))
            and _text(r.get("code")) not in RETIRED_CODES and not _removed(r.get("status"))}
    opened, latest = _read_pauses(engine, cars, today)
    return (_oil_alerts(cars, service_data, today, blocked=set(opened))
            + _downtime_alerts(cars, opened, latest, deadlines, today)
            + _repeat_alerts(cars, repairs_data, today))
