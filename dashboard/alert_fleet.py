"""Owner-only fleet notifications. Compute from existing data; never change it."""
from collections import defaultdict
from datetime import date, datetime, time
from hashlib import sha256
import math
from zoneinfo import ZoneInfo

from sqlalchemy import func, inspect, or_, select, text

from . import data
from fleetai.models import Downtime


MOSCOW = ZoneInfo("Europe/Moscow")
GPS_STALE_SECONDS = 3 * 60 * 60
GPS_SNAPSHOT_MAX_SECONDS = 20 * 60
DOCUMENT_WARN_DAYS = 14
SETTLEMENT_WARN_DAYS = 2

_ACTIVE_STATUSES = frozenset({"работает", "активна", "активен", "в работе", "в аренде",
                              "working", "active", "rented"})
_READY_STATUSES = _ACTIVE_STATUSES | frozenset({"свободна", "свободен", "без водителя",
                                                 "готова", "готова к аренде", "free"})
_SOLD_STATUSES = frozenset({"продана", "продан", "продано", "выведена из парка", "sold"})
_DOCUMENT_KINDS = {
    "insurance": "Страховка",
    "inspection": "Техосмотр",
    "license": "Разрешение / лицензия",
    "other": "Документ",
}


def _norm(value):
    return " ".join(str(value or "").strip().casefold().split())


def _code(row):
    return str(row.get("code") or "").strip()


def _status(row):
    return _norm(row.get("status"))


def _driver(row):
    return bool(str(row.get("driver") or "").strip())


def _date(value):
    if isinstance(value, datetime):
        return value.astimezone(MOSCOW).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    try:
        # Stored due_date / period_end are ISO calendar dates, not timestamps.
        return date.fromisoformat(str(value))
    except (ValueError, TypeError):
        return None


def _alert(ident, car, severity, title, detail, href):
    return dict(id=ident, group="fleet", car=car, severity=severity, title=title,
                detail=detail, href=href)


def _unavailable_codes(engine, now):
    """Known active preparation/downtime overrides a contradictory car status."""
    if engine is None:
        return set()
    codes = set()
    # Existing FleetAI datetimes are on the Moscow calendar.
    day = now.date()
    midnight = datetime.combine(day, time.min)
    current = now.replace(tzinfo=None)
    with engine.connect() as conn:
        inspector = inspect(conn)
        if inspector.has_table("downtime"):
            q = select(func.trim(Downtime.car_code)).where(
                or_(Downtime.start_date.is_(None), Downtime.start_date <= current),
                or_(Downtime.end_date.is_(None),
                    Downtime.end_date > midnight,
                    # Historical active intervals include their last day; the
                    # dashboard closes a completed repair at midnight with active=0.
                    (Downtime.active == 1) & (Downtime.end_date == midnight)))
            codes.update(str(r[0]).strip() for r in conn.execute(q) if r[0])
        if inspector.has_table("dashboard_preparation"):
            codes.update(str(r[0]).strip() for r in conn.execute(text(
                "SELECT trim(p.car_code) FROM dashboard_preparation p "
                "JOIN cars c ON trim(c.code)=trim(p.car_code) "
                "WHERE c.owner_type='investor' AND p.start_day<=:d AND p.end_day>=:d"),
                {"d": day.isoformat()}) if r[0])
    return codes


def _timestamp(value):
    # Wialon emits Unix seconds; missing, malformed, or zero timestamps are
    # not evidence that a known tracker stopped sending position data.
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) and result > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _gps_alerts(positions_data, active, now):
    if not isinstance(positions_data, dict) or not active:
        return []
    if positions_data.get("ok") is False or positions_data.get("error"):
        # A provider-wide failure cannot be attributed to an individual car.
        return [_alert("fleet:gps:provider", "", "warning",
                       "GPS: данные мониторинга недоступны",
                       "Не удалось обновить данные GPS. Проверьте связь с Wialon; состояние отдельных трекеров неизвестно.",
                       "#monitor")]
    received = _timestamp(positions_data.get("generated_at"))
    current = now.timestamp()
    if received is not None and (current - received > GPS_SNAPSHOT_MAX_SECONDS or received > current + 300):
        return [_alert("fleet:gps:snapshot", "", "warning", "GPS: данные мониторинга не обновились",
                       "Последняя проверка устарела. Обновите мониторинг; состояние отдельных трекеров неизвестно.",
                       "#monitor")]
    matched = defaultdict(list)
    for unit in positions_data.get("units") or []:
        code = str(unit.get("car_code") or "").strip()
        if code in active:
            timestamp = _timestamp(unit.get("time"))
            if timestamp is not None:
                matched[code].append(timestamp)
    out = []
    for code, stamps in sorted(matched.items()):
        # One fresh position is sufficient even when multiple units happen to
        # match a car. Ignore future timestamps (clock/data inconsistency).
        newest = max(stamps)
        age = current - newest
        if age >= GPS_STALE_SECONDS:
            hours = int(age // 3600)
            last = datetime.fromtimestamp(newest, MOSCOW).strftime("%d.%m %H:%M")
            out.append(_alert(f"fleet:gps:{code}", code, "critical" if hours >= 24 else "warning",
                              f"{code}: GPS давно не обновлялся",
                              f"Последняя позиция — {last} МСК (не менее {hours} ч назад). "
                              "Проверьте связь с трекером.", "#monitor"))
    return out


def _document_alerts(deadlines, cars, today):
    out = []
    seen = set()
    for row in deadlines or []:
        code = str(row.get("car") or "").strip()
        ident = row.get("id")
        kind = _norm(row.get("kind"))
        due = _date(row.get("due_date"))
        # Explicit user-provided document dates only; don't invent expiries
        # from purchase dates, filenames or missing document numbers.
        if (ident is None or kind not in _DOCUMENT_KINDS or due is None
                or code not in cars or _status(cars[code]) in _SOLD_STATUSES):
            continue
        remaining = (due - today).days
        if remaining > DOCUMENT_WARN_DAYS:
            continue
        key = f"fleet:document:{code}:{kind}:{ident}"
        if key in seen:
            continue
        seen.add(key)
        label = " ".join(str(row.get("label") or "").split())[:120]
        title = f"{code}: {_DOCUMENT_KINDS[kind]}"
        if label:
            title += f" — {label}"
        if remaining < 0:
            timing = f"Дата уже прошла ({-remaining} дн. назад)."
        elif remaining == 0:
            timing = "Указанный срок — сегодня."
        else:
            timing = f"Осталось {remaining} дн."
        out.append(_alert(key, code, "critical" if remaining <= 0 else "warning", title,
                          f"Дата по записи: {due:%d.%m.%Y}. {timing} Проверьте продление.", "#cars"))
    return out


def _investor_alerts(finance_data, today, cars):
    if not isinstance(finance_data, dict) or finance_data.get("period", "current") != "current":
        return []
    periods = defaultdict(list)
    for row in finance_data.get("cars") or []:
        code = _code(row)
        name = " ".join(str(row.get("investor_name") or "").split())[:120]
        owner = _norm(row.get("owner"))
        end = _date(row.get("period_end"))
        if (_norm(row.get("owner_type")) != "investor" or not name or end is None
                or not code or code in data.RETIRED_CODES):
            continue
        # Settlements for a sold vehicle may still exist in financial history
        # but are not part of the current fleet reminder.
        if code in cars and _status(cars[code]) in _SOLD_STATUSES:
            continue
        remaining = (end - today).days
        if not 0 <= remaining <= SETTLEMENT_WARN_DAYS:
            continue
        key = owner if owner and owner != "park" else _norm(name)
        periods[(key, end)].append((code, name))
    out = []
    for (key, end), rows in sorted(periods.items()):
        codes = sorted({code for code, _ in rows})
        name = rows[0][1]
        ident = sha256(key.encode("utf-8")).hexdigest()[:16]
        remaining = (end - today).days
        timing = "Сегодня последний день расчётного периода." if remaining == 0 else f"До конца периода {remaining} дн."
        out.append(_alert(f"fleet:settlement:{ident}:{end.isoformat()}", "", "warning" if remaining == 0 else "info",
                          f"Расчёт с инвестором: {name}",
                          f"{timing} Период до {end:%d.%m.%Y} включительно; машины: {', '.join(codes)}. "
                          "Сверьте отчёт и выплаты.", "#investors"))
    return out


def collect(engine, rentals, positions_data, finance_data, deadlines, now):
    """Return owner-only alerts from known fleet state, provider data and dates."""
    now = now.astimezone(MOSCOW) if now.tzinfo else now.replace(tzinfo=MOSCOW)
    if isinstance(rentals, dict):
        rentals = rentals.get("rentals") or []
    cars = {_code(row): row for row in (rentals or []) if _code(row) and _code(row) not in data.RETIRED_CODES}
    unavailable = _unavailable_codes(engine, now)
    active = {code for code, row in cars.items()
              if code not in unavailable and _driver(row) and _status(row) in _ACTIVE_STATUSES}
    out = []
    for code, row in sorted(cars.items()):
        if (code in data.PERSONAL_USE or code in unavailable or _driver(row)
                or _status(row) not in _READY_STATUSES):
            continue
        out.append(_alert(f"fleet:free:{code}", code, "warning", f"{code}: машина без водителя",
                          "По текущему статусу машина свободна для работы. Проверьте готовность и назначьте водителя.",
                          "#cars"))
    out.extend(_gps_alerts(positions_data, active, now))
    out.extend(_document_alerts(deadlines, cars, now.date()))
    out.extend(_investor_alerts(finance_data, now.date(), cars))
    return out
