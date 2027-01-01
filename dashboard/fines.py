"""Separate fine inbox, driver cabinet and opt-in Web Push. Never touches wallets."""
import base64
import hashlib
import hmac
import json
import os
import re
import time
from datetime import datetime, date
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import abort, jsonify, request, send_file
from sqlalchemy import Column, Integer, String, Float, Text, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import declarative_base, Session

from fleetai import auth
from fleetai.models import Car

Base = declarative_base()
MSK = ZoneInfo("Europe/Moscow")
STATUSES = ("draft", "open", "reported", "paid", "cancelled")
TRANS = str.maketrans("ABEKMHOPCTYX", "АВЕКМНОРСТУХ")


class Fine(Base):
    __tablename__ = "dashboard_fines"
    id = Column(Integer, primary_key=True)
    source_id = Column(String(128), unique=True)
    uin = Column(String(32), unique=True)
    plate = Column(String(20), nullable=False)
    car_code = Column(String(32))
    driver_name = Column(String(200))
    assignment_epoch = Column(Integer)
    amount = Column(Integer)   # kopecks, never a wallet entry
    violation_at = Column(String(16))
    due_date = Column(String(10))
    reason = Column(String(300), default="")
    notice_date = Column(String(10))
    status = Column(String(16), nullable=False, default="draft", index=True)
    created_at = Column(Float, nullable=False, default=time.time)
    updated_at = Column(Float, nullable=False, default=time.time)


class PushSub(Base):
    __tablename__ = "dashboard_fine_push_subscriptions"
    endpoint_hash = Column(String(64), primary_key=True)
    endpoint = Column(String(2048), nullable=False)
    p256dh = Column(String(128), nullable=False)
    auth_key = Column(String(64), nullable=False)
    session_hash = Column(String(64), nullable=False)
    car_code = Column(String(32), nullable=False, index=True)
    driver_name = Column(String(200), nullable=False)
    epoch = Column(Integer, nullable=False)
    last_signature = Column(String(64), default="")
    last_day = Column(String(10), default="")
    last_attempt = Column(Float, default=0)


def setup(engine, enabled):
    if enabled:
        Base.metadata.create_all(engine)


def available(engine):
    return inspect(engine).has_table(Fine.__tablename__)


def plate(value):
    norm = re.sub(r"\s+", "", str(value or "").upper()).translate(TRANS)
    if not re.fullmatch(r"[АВЕКМНОРСТУХ]\d{3}[АВЕКМНОРСТУХ]{2}\d{2,3}", norm):
        raise ValueError("Укажите полный госномер автомобиля")
    return norm


def car_for_plate(s, value):
    matches = []
    for c in s.scalars(select(Car)).all():
        try:
            if plate(c.plate) == value:
                matches.append(c)
        except ValueError:
            pass
    return matches[0] if len(matches) == 1 else None


def view(f, owner=False):
    data = {"id": f.id, "uin": f.uin, "plate": f.plate, "amount": f.amount,
            "violation_at": f.violation_at, "due_date": f.due_date,
            "reason": f.reason or "", "status": f.status}
    if owner:
        data.update(car=f.car_code, driver=f.driver_name, notice_date=f.notice_date, source_id=f.source_id)
    return data


def mine(s, car, epoch):
    return s.query(Fine).filter(Fine.car_code == car.code, Fine.driver_name == car.driver,
                                Fine.assignment_epoch == epoch, Fine.status.in_(STATUSES[1:]))


def list_mine(s, car, epoch):
    if not available(s.get_bind()):
        return []
    return [view(f) for f in mine(s, car, epoch).order_by(Fine.id.desc()).limit(100)]


def _fail(msg, status=400):
    return jsonify(ok=False, message=msg), status


def _day(value):
    return date.fromisoformat(str(value)).isoformat()


def details(data):
    uin = str(data.get("uin") or "").strip()
    if not re.fullmatch(r"\d{10,32}", uin):
        raise ValueError("Укажите УИН из постановления (10–32 цифры)")
    amount = data.get("amount")
    if type(amount) is not int or not 1 <= amount <= 50_000_000:
        raise ValueError("Укажите подтверждённую сумму штрафа в копейках")
    raw_at = str(data.get("violation_at") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", raw_at):
        raise ValueError("Укажите дату и время нарушения по Москве")
    at = datetime.fromisoformat(raw_at)
    if at.tzinfo is not None or at > datetime.now(MSK).replace(tzinfo=None):
        raise ValueError("Укажите время нарушения по Москве")
    due = _day(data.get("due_date"))
    if due < at.date().isoformat():
        raise ValueError("Срок оплаты не может быть раньше нарушения")
    reason = str(data.get("reason") or "").strip()
    if not reason or len(reason) > 300:
        raise ValueError("Укажите нарушение, до 300 символов")
    return dict(uin=uin, amount=amount, violation_at=at.isoformat(timespec="minutes"),
                due_date=due, reason=reason)


def insert_draft(s, data, *, require_source=False):
    source = str(data.get("source_id") or "").strip() or None
    if (require_source and not source) or (source and not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", source)):
        raise ValueError("Нужен уникальный ID уведомления")
    number = plate(data.get("plate"))
    notice = _day(data["notice_date"]) if data.get("notice_date") else None
    if source:
        existing = s.query(Fine).filter(Fine.source_id == source).first()
        if existing:
            if existing.plate != number:
                raise ValueError("Уведомление уже связано с другим госномером")
            return existing, False
    car = car_for_plate(s, number)
    f = Fine(source_id=source, plate=number, car_code=car.code if car else None, notice_date=notice)
    s.add(f)
    s.flush()
    return f, True


def register_owner(app, engine, *, write_engine, api_owner, write_guard, enabled):
    def require_write():
        write_guard()
        if not enabled:
            abort(403)

    @app.get("/api/v4/fines")
    def owner_fines():
        api_owner()
        if not enabled:
            return _fail("Раздел штрафов временно недоступен", 503)
        if not available(engine):
            return _fail("Хранилище штрафов не готово", 503)
        with Session(engine) as s:
            rows = s.query(Fine).order_by(Fine.id.desc()).limit(500).all()
            cars = [{"code": c.code, "plate": c.plate, "driver": c.driver}
                    for c in s.scalars(select(Car).order_by(Car.code)).all()]
            return jsonify(ok=True, fines=[view(x, True) for x in rows], cars=cars)

    def intake(data, require_source=False):
        if not isinstance(data, dict):
            return _fail("Некорректное уведомление")
        with Session(write_engine) as s:
            try:
                f, created = insert_draft(s, data, require_source=require_source)
                out = view(f, True)
                s.commit()
            except (ValueError, KeyError, TypeError) as e:
                return _fail(str(e))
            except IntegrityError:
                return _fail("Уведомление уже зарегистрировано, повторите запрос", 409)
        return jsonify(ok=True, fine=out, created=created)

    @app.post("/api/v4/fines")
    def new_fine():
        require_write()
        return intake((request.get_json(silent=True) or {}).get("data"))

    @app.post("/api/integrations/fines/v1/intake")
    def fine_intake():
        # Dedicated revocable token; only draft intake, no publication or reading.
        secret = app.config.get("FINE_INTAKE_TOKEN") or os.getenv("DASHBOARD_FINE_INTAKE_TOKEN") or ""
        supplied = request.headers.get("Authorization", "")
        if not enabled or len(secret) < 32 or not supplied.isascii() or not hmac.compare_digest(supplied, "Bearer " + secret):
            abort(403)
        if (request.content_length or 0) > 4096:
            abort(413)
        return intake(request.get_json(silent=True), require_source=True)

    @app.post("/api/v4/fines/<int:fid>/<action>")
    def fine_action(fid, action):
        require_write()
        data = (request.get_json(silent=True) or {}).get("data") or {}
        if not isinstance(data, dict):
            return _fail("Некорректный запрос")
        with Session(write_engine) as s:
            try:
                f = s.scalar(select(Fine).where(Fine.id == fid).with_for_update())
                if not f:
                    abort(404)
                if action == "publish":
                    if f.status != "draft":
                        return _fail("Штраф уже обработан", 409)
                    verified = details(data)
                    car = car_for_plate(s, f.plate)
                    if not car:
                        return _fail("Госномер не совпадает с единственной машиной парка")
                    locked = auth.lock_driver_assignment(s, car.code)
                    car = s.scalar(select(Car).where(Car.code == locked.code).execution_options(populate_existing=True)) if locked else None
                    if (not car or not car.driver or not auth._driver_code_unambiguous(s, car.code)
                            or plate(car.plate) != f.plate or data.get("verified_driver") != car.driver
                            or data.get("confirmed") is not True):
                        return _fail("Подтвердите, что текущий водитель был за рулём в момент нарушения", 409)
                    f.car_code, f.driver_name = car.code, car.driver
                    f.assignment_epoch = auth._epoch(s, car.code)
                    for key, value in verified.items():
                        setattr(f, key, value)
                    f.status = "open"
                elif action in ("paid", "cancelled", "reopen"):
                    if action == "paid" and f.status not in ("open", "reported"):
                        return _fail("Штраф не ожидает оплаты", 409)
                    if action == "cancelled" and f.status not in ("draft", "open", "reported"):
                        return _fail("Штраф уже закрыт", 409)
                    if action == "reopen" and f.status != "reported":
                        return _fail("Нет отметки водителя на проверке", 409)
                    f.status = "open" if action == "reopen" else action
                else:
                    abort(404)
                f.updated_at = time.time()
                s.flush()
                out = view(f, True)
                s.commit()
            except (ValueError, TypeError) as e:
                return _fail(str(e))
            except IntegrityError:
                return _fail("Этот УИН уже зарегистрирован", 409)
        return jsonify(ok=True, fine=out)


def push_config(app):
    public = app.config.get("PUSH_PUBLIC_KEY") or os.getenv("DASHBOARD_PUSH_PUBLIC_KEY")
    private = app.config.get("PUSH_PRIVATE_KEY") or os.getenv("DASHBOARD_PUSH_PRIVATE_KEY")
    subject = app.config.get("PUSH_SUBJECT") or os.getenv("DASHBOARD_PUSH_SUBJECT")
    return (public, private, subject) if public and private and subject else None


def valid_endpoint(endpoint):
    if not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 2048:
        return False
    try:
        p = urlsplit(endpoint)
        host = p.hostname or ""
        return (p.scheme == "https" and not p.username and not p.password and not p.fragment
                and p.port in (None, 443) and
                (host in ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com",
                          "push.services.mozilla.com", "wns2-by1p.notify.windows.com")
                 or host.endswith(".push.apple.com") or host.endswith(".notify.windows.com")))
    except ValueError:
        return False


def key_bytes(s, size):
    if not isinstance(s, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", s):
        return False
    try:
        b = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
        return len(b) == size and (size != 65 or b[0] == 4)
    except ValueError:
        return False


def register_driver(app, engine, *, open_car, gone, csrf_ok, enabled, static_dir, alerts_enabled=False):
    @app.get("/driver-manifest.webmanifest")
    def driver_manifest():
        resp = jsonify(name="Клевер Парк — водитель", short_name="Клевер Парк", id="/d",
                       start_url="/d", scope="/d", display="standalone", background_color="#080c0a",
                       theme_color="#080c0a", icons=[{"src": "/driver-icon.png", "sizes": "192x192", "type": "image/png"},
                                                   {"src": "/driver-icon-512.png", "sizes": "512x512", "type": "image/png"}])
        resp.mimetype = "application/manifest+json"
        return resp

    @app.get("/driver-icon.png")
    def driver_icon():
        return send_file(static_dir / "driver-icon.png", mimetype="image/png")

    @app.get("/driver-icon-512.png")
    def driver_icon_large():
        return send_file(static_dir / "driver-icon-512.png", mimetype="image/png")

    @app.get("/driver-sw.js")
    def driver_sw():
        # No caching or interception of financial requests; push only.
        resp = send_file(static_dir / "driver-sw.js", mimetype="application/javascript")
        resp.headers["Service-Worker-Allowed"] = "/d"
        return resp

    @app.post("/api/d/fines/<int:fid>/reported")
    def fine_reported(fid):
        if not enabled:
            abort(403)
        with Session(engine) as s:
            car, row = open_car(s)
            if car is None:
                return gone()
            if not csrf_ok(row):
                abort(403)
            f = mine(s, car, row.epoch).filter(Fine.id == fid).with_for_update().first()
            if not f:
                abort(404)
            if f.status not in ("open", "reported"):
                return _fail("Штраф уже закрыт", 409)
            f.status, f.updated_at = "reported", time.time()
            s.commit()
        return jsonify(ok=True)

    @app.route("/api/d/push", methods=["GET", "POST", "DELETE"])
    def driver_push():
        if not enabled or not push_config(app):
            return _fail("Уведомления пока не подключены", 503)
        if (request.content_length or 0) > 8192:
            abort(413)
        with Session(engine) as s:
            car, row = open_car(s)
            if car is None:
                return gone()
            if request.method == "GET":
                return jsonify(ok=True, public_key=push_config(app)[0])
            if not csrf_ok(row):
                abort(403)
            data = request.get_json(silent=True) or {}
            if not isinstance(data, dict) or not valid_endpoint(data.get("endpoint")):
                return _fail("Некорректное устройство")
            endpoint = data["endpoint"]
            digest = hashlib.sha256(endpoint.encode()).hexdigest()
            sub = s.get(PushSub, digest)
            if request.method == "DELETE":
                if sub and sub.session_hash == row.token_hash:
                    s.delete(sub)
                s.commit()
                return jsonify(ok=True)
            keys = data.get("keys")
            if not isinstance(keys, dict) or not key_bytes(keys.get("p256dh"), 65) or not key_bytes(keys.get("auth"), 16):
                return _fail("Некорректные ключи устройства")
            if sub is None:
                sub = PushSub(endpoint_hash=digest)
                s.add(sub)
            if sub.session_hash != row.token_hash:
                sub.last_signature, sub.last_day, sub.last_attempt = "", "", 0
            sub.endpoint, sub.p256dh, sub.auth_key = endpoint, keys["p256dh"], keys["auth"]
            sub.session_hash, sub.car_code, sub.driver_name, sub.epoch = row.token_hash, car.code, car.driver, row.epoch
            if alerts_enabled and data.get("alerts_v2") is True:
                from . import alerts
                s.flush()
                alerts.enable_driver(s,sub)
            s.commit()
        return jsonify(ok=True)


def send_push(app, sub, *, kind="fine", ttl=300):
    from pywebpush import webpush
    import requests

    # Refuse redirects even from approved push hosts.
    class NoRedirectSession(requests.Session):
        def post(self, url, **kwargs):
            kwargs["allow_redirects"] = False
            return super().post(url, **kwargs)

    public, private, subject = push_config(app)
    with NoRedirectSession() as session:
        webpush(subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth_key}},
                data=json.dumps({"kind": kind}, ensure_ascii=False),
                vapid_private_key=private, vapid_claims={"sub": subject}, ttl=ttl, timeout=5,
                requests_session=session)


def notify_due(app, engine, *, now=None, sender=None):
    """One new-fine alert and at most one reminder per Moscow day per device.
    Generic text only; revalidate authenticated session under assignment lock.
    """
    if not push_config(app) or not available(engine):
        return 0
    now = now or datetime.now(MSK)
    day = now.date().isoformat()
    sent = 0
    with Session(engine) as s:
        endpoints = s.scalars(select(PushSub.endpoint_hash)).all()
    for endpoint in endpoints:
        with Session(engine) as s:
            sub = s.get(PushSub, endpoint)
            if not sub:
                continue
            principal = auth.Principal("driver", sub.car_code, session_hash=sub.session_hash)
            car = auth.lock_driver_financial_car(s, principal, sub.car_code)
            sub = s.scalar(select(PushSub).where(PushSub.endpoint_hash == endpoint).with_for_update()
                           .execution_options(populate_existing=True))
            if not sub:
                continue
            if sub.session_hash != principal.session_hash:
                continue  # another session updated the subscription while we waited
            if (not car or sub.driver_name != car.driver or sub.epoch != auth._epoch(s, car.code)
                    or not valid_endpoint(sub.endpoint)):
                s.delete(sub)
                s.commit()
                continue
            ids = [str(x.id) for x in mine(s, car, sub.epoch).filter(Fine.status == "open").order_by(Fine.id).with_for_update().all()]
            if not ids:
                continue
            signature = hashlib.sha256(",".join(ids).encode()).hexdigest()
            if sub.last_signature == signature and sub.last_day == day:
                continue
            if sub.last_signature == signature and now.hour < 9:
                continue
            if now.timestamp() - (sub.last_attempt or 0) < 1800:
                continue
            # Lock held during a bounded provider call; old assignments cannot overtake it.
            sub.last_attempt = now.timestamp()
            try:
                (sender or send_push)(app, sub)
            except Exception as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in (404, 410):
                    s.delete(sub)
                s.commit()
                continue
            sub.last_signature, sub.last_day = signature, day
            s.commit()
            sent += 1
    return sent
