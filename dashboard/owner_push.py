"""Owner-only Web Push, independent of driver subscriptions and finance records."""
import hashlib
import hmac
import json
import time
from datetime import datetime
from flask import abort, jsonify, request, send_file, session
from sqlalchemy import Column, Float, String, Text, select, inspect
from sqlalchemy.orm import declarative_base, Session
from . import data, fines

Base = declarative_base()


class Subscription(Base):
    __tablename__ = "dashboard_owner_push"
    endpoint_hash = Column(String(64), primary_key=True)
    endpoint = Column(String(2048), nullable=False)
    p256dh = Column(String(128), nullable=False)
    auth_key = Column(String(64), nullable=False)
    owner = Column(String(128), nullable=False, index=True)
    password_fp = Column(String(32), nullable=False)
    seen = Column(Text, nullable=False, default="{}")
    last_digest = Column(String(10), nullable=False, default="")
    last_attempt = Column(Float, nullable=False, default=0)
    last_test = Column(Float, nullable=False, default=0)


def setup(write_engine):
    Base.metadata.create_all(write_engine, checkfirst=True)


def fingerprint(password_hash):
    return hashlib.sha256(password_hash.encode()).hexdigest()[:32]


def revoke_owner(engine, owner):
    with Session(engine) as s:
        s.query(Subscription).filter_by(owner=owner).delete()
        s.commit()


def revoke_device(engine, owner, endpoint):
    if not fines.valid_endpoint(endpoint):
        return
    with Session(engine) as s:
        s.query(Subscription).filter_by(owner=owner,endpoint_hash=hashlib.sha256(endpoint.encode()).hexdigest()).delete()
        s.commit()


def has_subscriptions(engine):
    with Session(engine) as s:
        return s.scalar(select(Subscription.endpoint_hash).limit(1)) is not None


def _valid_owner(read_engine, sub):
    owner = data.find_owner(read_engine, sub.owner)
    return bool(owner and hmac.compare_digest(fingerprint(owner["password_hash"]), sub.password_fp))


def _deliver(app, sub, *, kind):
    return fines.send_push(app, sub, kind=kind, ttl=21600 if kind=="owner_digest" else 3600 if kind!="owner_test" else 300)


def _send(app, s, sub, kind, sender):
    try:
        sender(app, sub, kind=kind)
        return True
    except Exception as error:
        if getattr(getattr(error, "response", None), "status_code", None) in (404, 410):
            s.delete(sub)
        else:
            app.logger.warning("owner push failed: %s", type(error).__name__)
        return False


def _state(report, previous, drafts):
    """Only material critical changes, including growing wallet deficit, once."""
    current, changed = {}, set()
    for row in report.get("alerts", []):
        ident, severity = row["id"], row["severity"]
        # Historical rent-period amounts need reconciliation, not urgent push.
        if ident.startswith("period:"):
            continue
        if ident.startswith("expense:"):
            current[ident] = 0
            if ident not in previous:
                changed.add("owner_expense")
            continue
        if severity != "critical":
            continue
        deficit, daily = int(row.get("deficit", 0)), int(row.get("daily_rent", 0))
        old = previous.get(ident)
        if old is None or (daily > 0 and deficit - old >= daily):
            changed.add("owner_critical")
            current[ident] = deficit
        else:
            current[ident] = min(deficit, old)
    for ident, old in previous.items():
        if ((ident.startswith("fleet:gps:") and not report.get("sources", {}).get("gps")) or
                (ident.startswith("repairs:oil:") and not report.get("sources", {}).get("service"))):
            current.setdefault(ident, old)
    for fine_id in drafts:
        ident = "fine:" + str(fine_id)
        current[ident] = 0
        if ident not in previous:
            changed.add("owner_fine")
    return current, changed


def notify_due(app, read_engine, write_engine, load_summary, *, now=None, sender=None):
    if not fines.push_config(app) or not has_subscriptions(write_engine):
        return 0
    now = now or datetime.now(fines.MSK)
    sender = sender or _deliver
    # Compute once, read-only alert summary. No writes except notification state.
    report = load_summary()
    with Session(write_engine) as s:
        endpoints = s.scalars(select(Subscription.endpoint_hash)).all()
        drafts = (s.scalars(select(fines.Fine.id).where(fines.Fine.status == "draft")).all()
                  if inspect(s.connection()).has_table(fines.Fine.__tablename__) else [])
    sent = 0
    for endpoint in endpoints:
        with Session(write_engine) as s:
            sub = s.scalar(select(Subscription).where(Subscription.endpoint_hash == endpoint).with_for_update())
            if not sub:
                continue
            if not fines.valid_endpoint(sub.endpoint) or not _valid_owner(read_engine, sub):
                s.delete(sub)
                s.commit()
                continue
            if now.timestamp() - sub.last_attempt < 300:
                continue
            previous = json.loads(sub.seen or "{}")
            current, changed = _state(report, previous, drafts)
            day = now.date().isoformat()
            if now.hour >= 9 and sub.last_digest != day:
                # A single morning notification covers all pending actions. Preserve
                # new fine notification separately so a fine draft is distinguishable.
                kind = "owner_digest"
            elif "owner_fine" in changed:
                kind = "owner_fine"
            elif "owner_expense" in changed:
                kind = "owner_expense"
            elif "owner_critical" in changed:
                kind = "owner_critical"
            else:
                sub.seen = json.dumps(current)
                s.commit()
                continue
            sub.last_attempt = now.timestamp()
            if _send(app, s, sub, kind, sender):
                # Keep unseen events pending when one kind takes priority.
                if kind == "owner_digest":
                    sub.last_digest = day
                    current = {k:v for k,v in current.items() if not k.startswith(("fine:", "expense:")) or k in previous}
                elif kind in ("owner_fine", "owner_expense"):
                    prefix = "fine:" if kind == "owner_fine" else "expense:"
                    current = {k:(previous[k] if k in previous and not k.startswith(prefix) else v)
                               for k,v in current.items() if k.startswith(prefix) or k in previous}
                sub.seen = json.dumps(current)
                sent += 1
            s.commit()
    return sent


def register(app, read_engine, write_engine, *, enabled, api_owner, write_guard, static_dir):
    @app.get("/owner-manifest.webmanifest")
    def owner_manifest():
        response = jsonify(name="FleetAI — Диспетчерская", short_name="FleetAI", id="/", start_url="/#alerts",
                           scope="/", display="standalone", background_color="#080c0a", theme_color="#080c0a",
                           icons=[{"src":"/driver-icon.png","sizes":"192x192","type":"image/png"},
                                  {"src":"/driver-icon-512.png","sizes":"512x512","type":"image/png"}])
        response.mimetype = "application/manifest+json"
        return response

    @app.get("/owner-sw.js")
    def owner_sw():
        # No fetch handler or financial caching. Driver's /d scope is more specific.
        return send_file(static_dir/"owner-sw.js", mimetype="application/javascript")

    @app.get("/owner-push.js")
    def owner_js():
        return send_file(static_dir/"owner-push.js", mimetype="application/javascript")

    @app.route("/api/v4/owner-push", methods=["GET","POST","DELETE"])
    def owner_push_api():
        owner = api_owner()
        if not enabled or not fines.push_config(app):
            return jsonify(ok=False,message="Уведомления пока не подключены"),503
        if request.method == "GET":
            return jsonify(ok=True, public_key=fines.push_config(app)[0])
        write_guard()
        if (request.content_length or 0) > 8192:
            abort(413)
        body = request.get_json(silent=True) or {}
        if not isinstance(body,dict):
            abort(400)
        if request.method == "DELETE" and body.get("all") is True:
            revoke_owner(write_engine, owner)
            return jsonify(ok=True)
        endpoint = body.get("endpoint")
        if not fines.valid_endpoint(endpoint):
            return jsonify(ok=False,message="Некорректное устройство"),400
        digest = hashlib.sha256(endpoint.encode()).hexdigest()
        with Session(write_engine) as s:
            sub = s.scalar(select(Subscription).where(Subscription.endpoint_hash == digest).with_for_update())
            if sub and sub.owner != owner:
                abort(403)
            if request.method == "DELETE":
                if sub:
                    s.delete(sub)
                s.commit()
                return jsonify(ok=True)
            if body.get("status") is True:
                return jsonify(ok=True, enabled=bool(sub and _valid_owner(read_engine,sub)))
            if body.get("test") is True:
                if not sub or not _valid_owner(read_engine,sub):
                    abort(403)
                if time.time() - sub.last_test < 60:
                    return jsonify(ok=False,message="Подождите минуту до повторного теста"),429
                sub.last_test = time.time()
                accepted = _send(app,s,sub,"owner_test",app.config.get("OWNER_PUSH_SENDER") or _deliver)
                s.commit()
                return (jsonify(ok=True) if accepted else
                        (jsonify(ok=False,message="Не удалось отправить тестовое уведомление"),502))
            keys = body.get("keys")
            if not isinstance(keys,dict) or not fines.key_bytes(keys.get("p256dh"),65) or not fines.key_bytes(keys.get("auth"),16):
                return jsonify(ok=False,message="Некорректные ключи устройства"),400
            if sub is None:
                if s.query(Subscription).filter_by(owner=owner).count() >= 8:
                    return jsonify(ok=False,message="Отключите старые устройства"),409
                sub = Subscription(endpoint_hash=digest,owner=owner,
                                   last_digest=datetime.now(fines.MSK).date().isoformat() if datetime.now(fines.MSK).hour>=9 else "")
                s.add(sub)
            sub.endpoint, sub.p256dh, sub.auth_key = endpoint, keys["p256dh"], keys["auth"]
            sub.password_fp = session["fp"]
            s.commit()
        return jsonify(ok=True)
