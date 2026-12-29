"""Owner-configured preparation periods; never reclassifies historical expenses."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import MetaData, Table, Column, String, select, inspect, text

meta = MetaData()
periods = Table("dashboard_preparation", meta,
    Column("car_code", String(20), primary_key=True),
    Column("start_day", String(10), nullable=False),
    Column("end_day", String(10), nullable=False))

def today():
    return datetime.now(ZoneInfo("Europe/Moscow")).date()

def get(engine, code):
    with engine.connect() as c:
        car = c.execute(text("SELECT owner_type, purchase_date FROM cars WHERE trim(code)=:code"), {"code":code}).mappings().first()
        if not car:
            raise ValueError("Машина не найдена")
        row = c.execute(select(periods).where(periods.c.car_code==code)).mappings().first() if inspect(c).has_table(periods.name) else None
    d = today()
    try:
        purchase = date.fromisoformat(car["purchase_date"] or "")
    except ValueError:
        purchase = d
    return dict(eligible=car["owner_type"]=="investor", start=row["start_day"] if row else "",
                end=row["end_day"] if row else "", suggested_end=(purchase+timedelta(days=29)).isoformat(),
                active=bool(row and row["start_day"]<=d.isoformat()<=row["end_day"] and car["owner_type"]=="investor"))

def set_period(engine, code, enabled, end):
    info = get(engine, code)
    if enabled and not info["eligible"]:
        raise ValueError("Режим доступен только для машины инвестора")
    d = today()
    if enabled:
        until = date.fromisoformat(str(end))
        if not d <= until <= d+timedelta(days=366):
            raise ValueError("Укажите дату окончания от сегодня до года вперёд")
        start = info["start"] if info["active"] else d.isoformat()
        end = until.isoformat()
    else:
        start, end = d.isoformat(), (d-timedelta(days=1)).isoformat()
    meta.create_all(engine, checkfirst=True)
    with engine.begin() as c:
        c.execute(periods.delete().where(periods.c.car_code==code))
        c.execute(periods.insert().values(car_code=code,start_day=start,end_day=end))
    return get(engine, code)

def active_codes(engine):
    if not inspect(engine).has_table(periods.name):
        return set()
    d = today().isoformat()
    with engine.connect() as c:
        return {r[0] for r in c.execute(text(
            "SELECT p.car_code FROM dashboard_preparation p JOIN cars c ON trim(c.code)=p.car_code "
            "WHERE c.owner_type='investor' AND p.start_day<=:d AND p.end_day>=:d"), {"d":d})}
