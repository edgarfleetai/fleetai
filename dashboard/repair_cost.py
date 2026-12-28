"""Private procurement cost ledger for agreed fixed-price services."""
from sqlalchemy import MetaData, Table, Column, Integer, DateTime, Text, select
from datetime import datetime

meta = MetaData()
costs = Table("dashboard_repair_cost", meta,
    Column("operation_id", Integer, primary_key=True),
    Column("actual_cost", Integer, nullable=False),
    Column("updated_at", DateTime, nullable=False),
    Column("reason", Text, nullable=False))

def ensure(engine):
    meta.create_all(engine, checkfirst=True)

def read(engine):
    from sqlalchemy import inspect
    if not inspect(engine).has_table(costs.name):
        return {}
    with engine.connect() as c:
        return {r.operation_id: r.actual_cost for r in c.execute(select(costs))}

def validate(value):
    if isinstance(value, bool) or not str(value).strip().isdigit():
        raise ValueError("Укажите фактическую себестоимость в целых рублях")
    v = int(value)
    if not 0 <= v <= 10000000:
        raise ValueError("Недопустимая себестоимость")
    return v

def save(engine, op_id, value, reason):
    value = validate(value)
    ensure(engine)
    with engine.begin() as c:
        old = c.execute(select(costs.c.actual_cost).where(costs.c.operation_id == op_id)).scalar_one_or_none()
        vals = dict(actual_cost=value, updated_at=datetime.now(), reason=str(reason or "")[:300])
        if old is None:
            c.execute(costs.insert().values(operation_id=op_id, **vals))
        else:
            c.execute(costs.update().where(costs.c.operation_id == op_id).values(**vals))
    return old
