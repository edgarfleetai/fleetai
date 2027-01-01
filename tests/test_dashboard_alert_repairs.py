from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from dashboard.alert_repairs import collect
from dashboard.vehicle_status import events
from fleetai.models import Downtime


NOW = datetime(2026, 12, 31, 10, 0, tzinfo=ZoneInfo("Europe/Moscow"))


def rental(code, status="Работает", driver="Тест", rate=185700):
    return {"code": code, "status": status, "driver": driver, "daily_rent": rate}


def oil(code, since, status, source="трекер"):
    return {"code": code, "oil": {"date": "2026-12-01", "interval_km": 15000,
                                 "since_km": since, "status": status, "how": source}}


def test_oil_use_validated_same_source_and_exclude_retired_and_sold():
    rentals = [rental("101"), rental("102"), rental("103", "Выведена из парка"),
               rental("119"), rental("104"), rental("105"), rental("106"),
               rental("107", "На ремонте"), rental("108", driver="")]
    readings = {"cars": [oil("101", 14000, "soon"), oil("102", 15250, "overdue"),
                          oil("103", 16000, "overdue"), oil("119", 16000, "overdue"),
                          oil("104", None, "unknown"), oil("105", 200, "soon"),
                          oil("106", 15000, "overdue", source=None),
                          oil("107", 15100, "overdue"), oil("108", 14500, "soon")]}
    result = collect(None, rentals, readings, {}, [], NOW)
    oil_rows = {a["car"]: a for a in result if a["id"].startswith("repairs:oil:")}
    assert set(oil_rows) == {"101", "102", "107", "108"}
    assert oil_rows["101"]["severity"] == "warning"
    assert oil_rows["102"]["severity"] == "critical"
    assert "250 км" in oil_rows["102"]["title"]
    assert oil_rows["101"]["driver"] is True
    assert "driver" not in oil_rows["107"] and "driver" not in oil_rows["108"]


def _db():
    engine = create_engine("sqlite:///:memory:")
    Downtime.__table__.create(engine)
    events.create(engine)
    return engine


def test_open_downtime_plan_and_readonly_opportunity_estimate():
    engine = _db()
    with Session(engine) as session:
        session.add_all([
            Downtime(car_code="100", start_date=datetime(2026, 12, 27), end_date=None, active=1),
            Downtime(car_code="101", start_date=datetime(2026, 12, 28), end_date=None, active=0),
            Downtime(car_code="102", start_date=datetime(2026, 12, 27), end_date=datetime(2026, 12, 29), active=0),
            Downtime(car_code="103", start_date=datetime(2026, 12, 28), end_date=None, active=1),
            Downtime(car_code="104", start_date=datetime(2026, 12, 28), end_date=None, active=1),
            Downtime(car_code="105", start_date=datetime(2026, 12, 28), end_date=None, active=1),
        ])
        session.commit()
    with engine.connect() as conn:
        before = conn.execute(select(Downtime.__table__)).all()
    # Read-only even on the production-style database connection.
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA query_only=ON")
    rentals = [rental("100", "На ремонте"), rental("101", "Простой"),
               rental("102"), rental("103", "После ДТП"), rental("104", "Простой"),
               rental("105"), rental("106", "Продана")]
    plans = [{"id": 1, "car": "100", "kind": "repair", "due_date": "2026-12-30", "label": "ремонт"},
             {"id": 2, "car": "103", "kind": "repair", "due_date": "2027-01-03", "label": "ремонт"},
             {"id": 3, "car": "104", "kind": "insurance", "due_date": "2026-12-31", "label": "ОСАГО"}]
    result = collect(engine, rentals, {}, {}, plans, NOW)
    rows = {a["car"]: a for a in result}
    assert set(rows) == {"100", "101", "104", "105"}
    assert rows["100"]["severity"] == "critical"
    assert "7 428 ₽" in rows["100"]["detail"]
    assert "не фактический убыток" in rows["100"]["detail"]
    assert "не указана" in rows["101"]["detail"]
    assert "не указана" in rows["104"]["detail"]
    assert "расходятся" in rows["105"]["title"] and "не оценены" in rows["105"]["detail"]
    with engine.connect() as conn:
        assert conn.execute(select(Downtime.__table__)).all() == before
    engine.dispose()


def test_pause_duration_fallback_to_real_status_event_and_no_fabricated_date():
    engine = _db()
    with engine.begin() as conn:
        conn.execute(events.insert().values(
            car_code="100", operation_key="test-key", recorded_at=datetime(2026, 12, 29),
            effective_date="2026-12-29", old_status="Работает", new_status="На ремонте",
            old_driver="Тест", detached=0, paused=1, balance=0, deposit=0,
            debt_created=0, actor="test", comment=""))
    rows = {a["car"]: a for a in collect(engine, [
        rental("100", "На ремонте"), rental("101", "Простой")], {}, {}, [], NOW)}
    assert "2 дн." in rows["100"]["title"]
    assert "29.12.2026" in rows["100"]["detail"]
    assert "нет подтверждённой даты" in rows["101"]["title"]
    assert "Потенциальная аренда" not in rows["101"]["detail"]
    engine.dispose()


def test_repeat_parts_same_position_distinct_dates_recent_and_uncertain_without_position():
    def p(i, name, position, day, status="Установлена"):
        return {"id": i, "car": "100", "name": name, "position": position,
                "date": day, "status": status}
    parts = [
        p(1, "ШРУС", "слева", "2026-12-01"),
        p(2, " шрус ", "Слева", "2026-12-15"),
        p(3, "ШРУС", "слева", "2026-12-15"),  # same day duplicate
        p(4, "ШРУС", "справа", "2026-12-20"),
        p(5, "Рычаг", "", "2026-12-03"),
        p(6, "рычаг", "", "2026-12-17"),
        p(7, "Стартер", "", "2026-10-01"),
        p(8, "Стартер", "", "2026-10-10"),  # stale pair
        p(9, "Масляный фильтр", "", "2026-12-01"),
        p(10, "Масляный фильтр", "", "2026-12-20"),  # routine consumable
        p(11, "Генератор", "", "2026-12-05"),
        p(12, "Генератор", "", "2026-12-20", "На складе"),
    ]
    first = collect(None, [rental("100")], {}, {"parts": parts}, [], NOW)
    second = collect(None, [rental("100")], {}, {"parts": parts[::-1]}, [], NOW)
    assert len(first) == 2
    assert any("Позиция" in a["detail"] for a in first)
    assert any("Возможно, это разные детали" in a["detail"] for a in first)
    assert {a["id"] for a in first} == {a["id"] for a in second}
    assert all("driver" not in a for a in first)
