"""Owner-only draft notebook. Parsing never posts financial operations."""
import re
import hashlib
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import date, datetime
from sqlalchemy import MetaData, Table, Column, String, Text, Integer, DateTime, select, inspect, text

meta = MetaData()
notes = Table("dashboard_notebook", meta,
    Column("day", String(10), primary_key=True),
    Column("body", Text, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("updated_at", DateTime, nullable=False))
marks = Table("dashboard_notebook_marks", meta,
    Column("day", String(10), primary_key=True),
    Column("entry_key", String(64), primary_key=True),
    Column("detail", Text, nullable=False),
    Column("updated_at", DateTime, nullable=False))

def check_day(day):
    return date.fromisoformat(day).isoformat()

def read(engine, day):
    day = check_day(day)
    if not inspect(engine).has_table(notes.name):
        return dict(day=day, body="", revision=0, marks={}, days=[])
    with engine.connect() as c:
        row = c.execute(select(notes).where(notes.c.day == day)).mappings().first()
        days = list(c.execute(select(notes.c.day).order_by(notes.c.day.desc()).limit(100)).scalars())
        done = dict(c.execute(select(marks.c.entry_key, marks.c.detail).where(marks.c.day == day)).all()) if inspect(engine).has_table(marks.name) else {}
    return dict(day=day, body=row["body"] if row else "", revision=row["revision"] if row else 0, marks=done, days=days)

def save(engine, day, body, revision):
    day = check_day(day)
    if not isinstance(body, str) or len(body) > 40000:
        raise ValueError("Заметка слишком длинная (максимум 40000 символов)")
    meta.create_all(engine, checkfirst=True)
    with engine.begin() as c:
        row = c.execute(select(notes).where(notes.c.day == day).with_for_update()).mappings().first()
        old = row["revision"] if row else 0
        if old != int(revision):
            raise ValueError("Заметка изменена на другом устройстве. Скопируйте свой текст и обновите страницу.")
        values = dict(body=body, revision=old+1, updated_at=datetime.now())
        if row:
            c.execute(notes.update().where(notes.c.day == day).values(**values))
        else:
            c.execute(notes.insert().values(day=day, **values))
    return old+1

def mark(engine, day, key, detail):
    day = check_day(day)
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("Неверный идентификатор записи")
    meta.create_all(engine, checkfirst=True)
    with engine.begin() as c:
        old = c.execute(select(marks.c.entry_key).where(marks.c.day == day, marks.c.entry_key == key)).first()
        if not old:
            c.execute(marks.insert().values(day=day, entry_key=key, detail=str(detail)[:500], updated_at=datetime.now()))

def money_parts(raw):
    """Extract whole-ruble prices; exclude explicit quantities and mileage."""
    result = []
    previous = 0
    for m in re.finditer(r"(?<!\d)(?<!\d[.,])(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{1,8})(?!\d|[.,]\d)", raw):
        before = raw[previous:m.start()].strip(" ,;:-")
        after = raw[m.end():]
        previous = m.end()
        if re.match(r"\s*(?:л(?:итр\w*)?|шт(?:ук\w*)?|км|кг|мм|час\w*|дн\w*|%)(?![а-яё])", after, re.I) or re.search(r"\b(?:пробег|количество|кол-во|артикул)\s*[:=]?\s*$", before, re.I):
            continue
        amount = int(re.sub(r"\s", "", m.group()))
        if amount > 0:
            result.append({"name": before or "Сумма", "amount": amount})
    return result

def parse(body, codes):
    """Known codes at the start of a line or before a new phrase set context.
    Unknown or ambiguous amounts never become a ready payment automatically."""
    known = set(codes)
    context = ""
    entries = []
    occurrences = {}
    for original in body.splitlines():
        line = original.strip()
        if not line:
            continue
        # A known code is a boundary only when followed by text, not a trailing price.
        # Inline codes can also be prices: flag the split for human review.
        matches = list(re.finditer(r"(?<!\S)(\d{3})(?=\s+\S|$)", line))
        starts = [m for m in matches if m.group(1) in known and (m.start() == 0 or re.match(r"\s+[А-Яа-яЁё]", line[m.end():]))]
        # A code after a complete priced item is a plausible new vehicle.
        # A code immediately after a label could itself be the price:
        # keep the entire line in review in that case.
        if len(starts)>1 and starts[0].start()==0:
            boundaries = [line[starts[i].end():starts[i+1].start()].strip()
                          for i in range(len(starts)-1)]
            safe = all(money_parts(segment) and re.search(r"\d\s*(?:₽|руб\.?|р\.?)?[\s,;]*$", segment, re.I)
                       for segment in boundaries)
            # If a trailing code is part of a grouped thousands price,
            # the preceding segment ends in a short standalone number.
            safe = safe and not any(re.search(r"(?<!\d)\d{1,3}$", segment) and not re.search(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+$", segment) and len(money_parts(segment)) < 2 for segment in boundaries)
        else:
            safe = False
        pieces = []
        if starts:
            if starts[0].start():
                pieces.append((context, line[:starts[0].start()].strip(), True))
            for n,m in enumerate(starts):
                end = starts[n+1].start() if n+1 < len(starts) else len(line)
                pieces.append((m.group(1), line[m.end():end].strip(), (len(starts)>1 and not safe) or (m.start()>0 and not safe)))
            context = starts[-1].group(1)
        else:
            unknown = re.match(r"^(\d{3})\s+", line)
            if unknown and unknown.group(1) not in known:
                context = ""
            pieces = [(context,line,False)]
        for code, raw, ambiguous in pieces:
            if not raw:
                continue
            low = raw.lower()
            parts = money_parts(raw)
            amounts = [p["amount"] for p in parts]
            kind = "review"
            if re.search(r"не\s*оплач|не\s*плат|не\s*делали|должен|долг|провер|не\s*помню",low):
                kind = "review"
            elif re.search(r"надо\s*куп|нужно\s*куп|заказать|купить",low):
                kind = "task"
            elif re.search(r"простой|стоит|после дтп",low):
                kind = "review"
            elif code and re.search(r"получил|оплата аренды|заплатил|внес|внёс|частично",low) and len(amounts)==1:
                kind = "income"
            elif code and re.search(r"ремонт|работ|замен|масл|фильтр|колод|стойк|подшип|термостат|шин|генератор|сайлент|наконечник|материал|купил|диск|свеч|катушк|привод|шрус|рычаг|амортизатор|пружин|прокладк|ремень|ролик|насос|радиатор|ступиц|сцеплен|аккумулятор|подушк|глушител|стартер|пыльник|антифриз|заправк|топлив|бензин|госпошлин|техосмотр|мойк|эвакуатор|шиномонтаж|регистрац",low) and amounts:
                kind = "expense"
            amount = sum(amounts) if kind == "expense" else amounts[0] if kind == "income" else None
            if ambiguous:
                kind = "review"
                amount = None
            command = (f"{code} получил {amount}" if kind == "income" else f"{code} расход {raw}" if kind == "expense" else "")
            base = f"{code}|{raw}"
            occurrences[base] = occurrences.get(base,0)+1
            key = hashlib.sha256(f"{base}|{occurrences[base]}".encode()).hexdigest()
            entries.append(dict(key=key, car=code, raw=raw, kind=kind, amount=amount, command=command, ambiguous=ambiguous, parts=parts if kind == "expense" else []))
    return entries

def analyze(engine, body):
    with engine.connect() as c:
        codes = [str(x[0]).strip() for x in c.execute(text("SELECT code FROM cars"))]
    return parse(body, codes)

# Internal context, set only by the authenticated dashboard endpoint.
_posting = ContextVar("notebook_posting", default=None)

@contextmanager
def posting(engine, day, key):
    day = check_day(day)
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("Неверный идентификатор записи")
    meta.create_all(engine, checkfirst=True)
    token = _posting.set((day, key))
    try:
        yield
    finally:
        _posting.reset(token)

def record_operation(session, op_id):
    """Insert the unique mark in the SAME transaction as the money operation.
    A concurrent/repeated insert fails, rolling back the duplicate transaction."""
    context = _posting.get()
    if context is None:
        return
    day, key = context
    session.execute(marks.insert().values(day=day, entry_key=key,
        detail=f"Записано. Операция #{int(op_id)}", updated_at=datetime.now()))

def get_entry(engine, day, key):
    data = read(engine, day)
    entry = next((e for e in analyze(engine, data["body"]) if e["key"] == key), None)
    if not entry or entry["kind"] not in ("income", "expense"):
        raise ValueError("Финансовая запись не найдена. Повторите разбор заметки.")
    return entry, data["marks"].get(key)
