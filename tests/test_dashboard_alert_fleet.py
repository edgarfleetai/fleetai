"""Fleet alert rules use evidence already in the dashboard and are read-only."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, text

from dashboard.alert_fleet import collect


NOW = datetime(2026, 12, 14, 9, 0, tzinfo=ZoneInfo("Europe/Moscow"))


def rental(code, status="Работает", driver=""):
    return {"code": code, "status": status, "driver": driver}


def by_id(alerts):
    return {x["id"]: x for x in alerts}


def test_free_cars_exclude_personal_retired_idle_and_repair():
    rentals = [rental("201"), rental("202", "Свободна"), rental("203", driver="Есть"),
               rental("267"), rental("119"), rental("204", "Простой"),
               rental("205", "На ремонте"), rental("206", "После ДТП"),
               rental("207", "Выведена из парка"), rental("208", "Не работает"),
               rental("209", "")]
    alerts = collect(None, rentals, {}, {}, [], NOW)
    assert {a["car"] for a in alerts} == {"201", "202"}
    assert all(a["group"] == "fleet" and a["href"] == "#cars" for a in alerts)
    assert all("дней" not in a["detail"] for a in alerts)


def test_current_downtime_or_preparation_overrides_working_state(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "alerts.sqlite"))
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE cars (code TEXT, owner_type TEXT)"))
        conn.execute(text("INSERT INTO cars VALUES ('201','investor'),('202','own'),('203','own')"))
        conn.execute(text("CREATE TABLE dashboard_preparation (car_code TEXT,start_day TEXT,end_day TEXT)"))
        conn.execute(text("INSERT INTO dashboard_preparation VALUES ('201','2026-12-01','2026-12-20')"))
        conn.execute(text("CREATE TABLE downtime (id INTEGER, car_code TEXT,start_date DATETIME,end_date DATETIME,active INTEGER)"))
        conn.execute(text("INSERT INTO downtime VALUES (1,'202','2026-12-10',null,1)"))
        conn.execute(text("INSERT INTO downtime VALUES (2,'203','2026-12-10','2026-12-13',0)"))
    alerts = collect(engine, [rental("201"), rental("202"), rental("203")], {}, {}, [], NOW)
    assert [a["car"] for a in alerts] == ["203"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM downtime")).scalar_one() == 2
        assert conn.execute(text("SELECT count(*) FROM dashboard_preparation")).scalar_one() == 1
    engine.dispose()


def test_gps_only_confirmed_stale_current_rentals_without_coordinates():
    rentals = [rental("201", driver="Есть"), rental("202", driver="Есть"), rental("203"),
               rental("204", "Простой", "Есть"), rental("205", driver="Есть"),
               rental("206", driver="Есть"), rental("207", driver="Есть")]
    def unit(code, hours):
        return {"car_code": code, "time": (NOW - timedelta(hours=hours)).timestamp()
                if hours is not None else None, "lat": 55.123456, "lon": 52.987654}
    snapshot = {"ok": True, "generated_at": NOW.timestamp(), "units": [
        unit("201", 4), unit("202", 9), unit("202", .1), unit("203", 24),
        unit("204", 24), unit("205", None), unit("206", -1), unit("207", 25)]}
    found = by_id(collect(None, rentals, snapshot, {}, [], NOW))
    assert found["fleet:gps:201"]["severity"] == "warning"
    assert found["fleet:gps:207"]["severity"] == "critical"
    assert {k for k in found if k.startswith("fleet:gps:")} == {"fleet:gps:201", "fleet:gps:207"}
    assert "55.123456" not in repr(found) and "52.987654" not in repr(found)


def test_provider_failure_never_claims_individual_trackers_failed():
    rentals = [rental("201", driver="Есть"), rental("202", driver="Есть")]
    old = (NOW - timedelta(hours=72)).timestamp()
    found = collect(None, rentals, {"ok": False, "error": "Provider error", "units": [
        {"car_code": "201", "time": old}]}, {}, [], NOW)
    assert len(found) == 1 and found[0]["id"] == "fleet:gps:provider" and found[0]["car"] == ""
    found = collect(None, rentals, {"ok": True, "generated_at": old, "units": [
        {"car_code": "201", "time": old}]}, {}, [], NOW)
    assert len(found) == 1 and found[0]["id"] == "fleet:gps:snapshot" and found[0]["car"] == ""


def test_document_deadlines_only_from_recorded_dates():
    rows = [rental("201", driver="Есть"), rental("202", "На ремонте"), rental("203", "Продана")]
    deadlines = [{"id": 1, "car": "201", "kind": "insurance", "label": "ОСАГО", "due_date": "2026-12-14"},
                 {"id": 2, "car": "202", "kind": "license", "label": "", "due_date": "2026-12-28"},
                 {"id": 3, "car": "201", "kind": "inspection", "label": "", "due_date": "2026-12-13"},
                 {"id": 4, "car": "201", "kind": "other", "label": "", "due_date": "2026-12-29"},
                 {"id": 5, "car": "201", "kind": "other", "label": "", "due_date": ""},
                 {"id": 6, "car": "203", "kind": "insurance", "label": "", "due_date": "2026-12-01"},
                 {"id": 7, "car": "201", "kind": "repair", "label": "", "due_date": "2026-12-14"}]
    found = by_id(collect(None, rows, {}, {}, deadlines, NOW))
    assert len(found) == 3
    assert found["fleet:document:201:insurance:1"]["severity"] == "critical"
    assert found["fleet:document:201:inspection:3"]["severity"] == "critical"
    assert found["fleet:document:202:license:2"]["severity"] == "warning"
    assert "ОСАГО" in found["fleet:document:201:insurance:1"]["title"]


def test_settlement_uses_period_end_and_deduplicates_by_owner_date():
    def investor(code, name, owner, end, typ="investor"):
        return dict(code=code, investor_name=name, owner=owner, owner_type=typ, period_end=end, period_due=10)
    finance = {"period": "current", "cars": [
        investor("201", "Инвестор А", "ilya", "2026-12-15"),
        investor("202", "ИНВЕСТОР А", "ilya", "2026-12-15"),
        investor("203", "Инвестор А", "ilya", "2026-12-16"),
        investor("204", "Инвестор Б", "mark", "2026-12-18"),
        investor("205", "Инвестор Б", "mark", "2026-12-14", typ="own"),
        investor("206", "", "mark", "2026-12-14"),
        investor("207", "Инвестор В", "park", "2026-12-14"),
        investor("208", "Инвестор А", "ilya", "2026-12-10"),
        investor("209", "Инвестор Г", "park", "2026-12-14"),
    ]}
    found = collect(None, [], {}, finance, [], NOW)
    assert len(found) == 4 and len({a["id"] for a in found}) == 4
    first = next(a for a in found if "201, 202" in a["detail"])
    assert "15.12.2026" in first["detail"]
    assert {a["severity"] for a in found} == {"warning", "info"}
    assert all(a["car"] == "" and a["href"] == "#investors" for a in found)
    assert collect(None, [], {}, {**finance, "period": "previous"}, [], NOW) == []
