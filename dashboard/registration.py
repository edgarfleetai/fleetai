"""Invite-only driver applications, intentionally off until RU deployment and legal review.

No passport/license fields or images. This module cannot assign a vehicle, sign a
contract, create a rental, charge a wallet, send messages, or immobilize a vehicle.
"""
import hashlib
import hmac
import os
import re
import secrets
import time
from flask import abort, jsonify, request, send_file, session
from sqlalchemy import Column, Float, String, select, text, inspect, func
from sqlalchemy.orm import declarative_base, Session
from fleetai.models import Car

Base=declarative_base()
COOKIE="__Host-fa-registration"
INVITE_TTL=48*3600
APPLICATION_TTL=7*86400
TOKEN_RE=re.compile(r"^[A-Za-z0-9_-]{40,100}$")


class Application(Base):
    __tablename__="dashboard_driver_applications"
    id=Column(String(32),primary_key=True)
    owner=Column(String(128),nullable=False,index=True)
    car_code=Column(String(32),nullable=False)
    invite_hash=Column(String(64),nullable=False,unique=True)
    candidate_hash=Column(String(64),unique=True)
    csrf=Column(String(64))
    status=Column(String(24),nullable=False,default="invited")
    full_name=Column(String(128),nullable=False,default="")
    phone=Column(String(16),nullable=False,default="")
    secondary_phone=Column(String(16),nullable=False,default="")
    notice_version=Column(String(64),nullable=False,default="")
    contract_id=Column(String(64))
    expires_at=Column(Float,nullable=False)
    created_at=Column(Float,nullable=False,default=time.time)


def _token():
    return secrets.token_urlsafe(32)


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _phone(value,optional=False):
    if not isinstance(value,str) or len(value)>32:
        raise ValueError("Укажите телефон")
    if optional and not value.strip():
        return ""
    if not re.fullmatch(r"[+0-9 ()-]+",value):
        raise ValueError("Укажите телефон")
    number=re.sub(r"\D","",value)
    if len(number)==11 and number[0] in "78":
        number="7"+number[1:]
    elif len(number)==10:
        number="7"+number
    else:
        raise ValueError("Телефон должен содержать 10 или 11 цифр")
    return "+"+number


def _name(value):
    if not isinstance(value,str) or not 4<=len(value.strip())<=128:
        raise ValueError("Укажите ФИО")
    if not re.fullmatch(r"[А-Яа-яЁёA-Za-z\s.'’-]+",value):
        raise ValueError("Укажите ФИО")
    return " ".join(value.split())


def _match_name(left,right):
    return " ".join(str(left or "").casefold().replace("ё","е").split())==" ".join(str(right or "").casefold().replace("ё","е").split())


def setup(engine):
    Base.metadata.create_all(engine,checkfirst=True)


def purge_expired(engine):
    """Retention housekeeping, never touches any fleet, contract or wallet table."""
    with Session(engine) as s:
        n=s.query(Application).filter(Application.expires_at<=time.time()).delete(synchronize_session=False)
        s.commit()
        return n


def ready(app):
    # This is an operator attestation, NOT automatic geolocation. Never enable
    # until app + database + contract processing are in Russia and legal review is complete.
    return (app.config.get("REGISTRATION_READY") is True
            and app.config.get("REGISTRATION_DATA_REGION")=="RU"
            and bool(app.config.get("REGISTRATION_NOTICE_VERSION"))
            and bool(app.config.get("REGISTRATION_NOTICE_TEXT")))


def _wipe(row,revoke=True):
    row.full_name=row.phone=row.secondary_phone=""
    if revoke:
        row.csrf=row.candidate_hash=None


def _contract(s,row,cid):
    if not isinstance(cid,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",cid):
        return None
    if not inspect(s.connection()).has_table("driver_contracts"):
        return None
    # No passport number or document copy is fetched.
    c=s.execute(text("SELECT id,car_code,driver_name,phone,status,signed_at,pdf_sha256 "
                     "FROM driver_contracts WHERE id=:i"),{"i":cid}).mappings().first()
    if not c or str(c["car_code"]).strip()!=row.car_code or not _match_name(c["driver_name"],row.full_name):
        return None
    try:
        if _phone(c["phone"])!=row.phone:
            return None
    except ValueError:
        return None
    return c if c["status"]=="signed" and c["signed_at"] and c["pdf_sha256"] else None


def register(app,read_engine,write_engine,*,enabled,api_owner,write_guard,same_origin,public_url,static_dir):
    def available():
        if not enabled:
            abort(503)

    def json_body():
        if (request.content_length or 0)>8192:
            abort(413)
        body=request.get_json(silent=True)
        if not isinstance(body,dict):
            abort(400)
        return body

    def candidate(s,lock=False):
        token=request.cookies.get(COOKIE,"")
        if not TOKEN_RE.fullmatch(token):
            abort(401)
        q=select(Application).where(Application.candidate_hash==_digest(token))
        row=s.scalar(q.with_for_update() if lock else q)
        if not row or row.expires_at<=time.time():
            abort(401)
        return row

    def candidate_guard(row):
        supplied=request.headers.get("X-CSRF","")
        if not same_origin() or not row.csrf or not supplied.isascii() or not hmac.compare_digest(row.csrf,supplied):
            abort(403)

    def view(row,owner=False):
        out=dict(status=row.status,car_code=row.car_code,full_name=row.full_name,
                 phone=row.phone,secondary_phone=row.secondary_phone,expires_at=row.expires_at)
        if owner:
            out.update(id=row.id,contract_id=row.contract_id)
        else:
            out.update(csrf=row.csrf)
        return out

    @app.get("/d/register")
    def registration_page():
        available()
        return send_file(static_dir/"registration.html",mimetype="text/html",max_age=0)

    @app.get("/d/register-manifest.webmanifest")
    def registration_manifest():
        available()
        response=jsonify(name="Клевер Парк — водитель",short_name="Клевер Парк",id="/d",
                         start_url="/d/register",scope="/d",display="standalone",
                         icons=[{"src":"/driver-icon.png","sizes":"192x192","type":"image/png"},
                                {"src":"/driver-icon-512.png","sizes":"512x512","type":"image/png"}])
        response.mimetype="application/manifest+json"
        return response

    @app.get("/d/register.js")
    def registration_script():
        available()
        return send_file(static_dir/"registration.js",mimetype="application/javascript",max_age=0)

    @app.get("/registrations")
    def registration_owner_page():
        available()
        if not api_owner():
            abort(401)
        return send_file(static_dir/"registration-owner.html",mimetype="text/html",max_age=0)

    @app.get("/registrations.js")
    def registration_owner_script():
        available()
        return send_file(static_dir/"registration-owner.js",mimetype="application/javascript",max_age=0)

    @app.post("/api/v4/registrations/invite")
    def create_invite():
        available()
        owner=write_guard() or api_owner()
        body=json_body()
        code=str(body.get("car_code") or "").strip()[:32]
        with Session(write_engine) as s:
            car=s.scalar(select(Car).where(func.trim(Car.code)==code).with_for_update())
            if not car or (car.driver or "").strip():
                return jsonify(ok=False,message="Выберите свободную машину без водителя"),409
            # One current invitation/registration per vehicle, no duplicated applicants.
            active=s.scalar(select(Application.id).where(Application.car_code==code,
                Application.expires_at>time.time(),Application.status.in_(("invited","claimed","submitted","verified","ready"))).limit(1))
            if active:
                return jsonify(ok=False,message="У машины уже есть активная заявка"),409
            raw=_token()
            s.add(Application(id=secrets.token_hex(16),owner=owner,car_code=code,
                              invite_hash=_digest(raw),expires_at=time.time()+INVITE_TTL))
            s.commit()
        return jsonify(ok=True,url=public_url+"/d/register#invite="+raw)

    @app.get("/api/v4/registrations")
    def owner_list():
        available()
        owner=api_owner()
        now=time.time()
        with Session(write_engine) as s:
            rows=s.scalars(select(Application).where(Application.owner==owner,Application.expires_at>now).order_by(Application.created_at.desc()).limit(100)).all()
            return jsonify(ok=True,applications=[view(x,True) for x in rows],csrf=session.get("csrf",""))

    @app.post("/api/v4/registrations/<ident>/<action>")
    def owner_action(ident,action):
        available()
        owner=write_guard() or api_owner()
        body=json_body()
        with Session(write_engine) as s:
            row=s.scalar(select(Application).where(Application.id==ident,Application.owner==owner).with_for_update())
            if not row or row.expires_at<=time.time():
                abort(404)
            if action=="reject":
                row.status="rejected"
                _wipe(row,revoke=False)
            elif action=="verify":
                if row.status!="submitted" or body.get("originals_checked") is not True:
                    return jsonify(ok=False,message="Подтвердите проверку оригиналов и номера телефона"),409
                row.status="verified"
            elif action=="activate":
                if row.status!="verified" or body.get("handover_confirmed") is not True:
                    return jsonify(ok=False,message="Подтвердите выдачу автомобиля"),409
                contract=_contract(s,row,body.get("contract_id"))
                if not contract:
                    return jsonify(ok=False,message="Не найден подписанный договор этого водителя и машины"),409
                car=s.scalar(select(Car).where(func.trim(Car.code)==row.car_code).with_for_update())
                if not car or not _match_name(car.driver,row.full_name):
                    return jsonify(ok=False,message="Сначала назначьте подтверждённого водителя в обычном учёте"),409
                row.contract_id=contract["id"]
                row.status="ready"
            else:
                abort(404)
            s.commit()
            return jsonify(ok=True,status=row.status)

    @app.post("/api/registration/claim")
    def claim():
        available()
        if not same_origin():
            abort(403)
        token=json_body().get("invite")
        if not isinstance(token,str) or not TOKEN_RE.fullmatch(token):
            abort(401)
        with Session(write_engine) as s:
            row=s.scalar(select(Application).where(Application.invite_hash==_digest(token)).with_for_update())
            if not row or row.status!="invited" or row.expires_at<=time.time():
                abort(401)
            session_token=_token()
            row.candidate_hash=_digest(session_token)
            row.csrf=_token()
            row.status="claimed"
            row.expires_at=time.time()+APPLICATION_TTL
            s.commit()
            response=jsonify(ok=True,**view(row))
            response.set_cookie(COOKIE,session_token,secure=True,httponly=True,samesite="Lax",path="/",max_age=APPLICATION_TTL)
            return response

    @app.get("/api/registration/me")
    def candidate_me():
        available()
        with Session(write_engine) as s:
            row=candidate(s)
            return jsonify(ok=True,**view(row),notice_version=app.config["REGISTRATION_NOTICE_VERSION"],
                           notice_text=app.config["REGISTRATION_NOTICE_TEXT"])

    @app.post("/api/registration/submit")
    def submit():
        available()
        body=json_body()
        # Explicit field allowlist, including no identity-document numbers or uploads.
        if set(body)!={"full_name","phone","secondary_phone","notice_version","acknowledged"}:
            abort(400)
        if body["acknowledged"] is not True or body["notice_version"]!=app.config["REGISTRATION_NOTICE_VERSION"]:
            return jsonify(ok=False,message="Ознакомьтесь с информацией об обработке данных"),400
        try:
            full_name=_name(body["full_name"])
            phone=_phone(body["phone"])
            secondary=_phone(body["secondary_phone"],True)
        except ValueError as e:
            return jsonify(ok=False,message=str(e)),400
        with Session(write_engine) as s:
            row=candidate(s,True)
            candidate_guard(row)
            if row.status!="claimed":
                abort(409)
            row.full_name,row.phone,row.secondary_phone=full_name,phone,secondary
            row.notice_version=body["notice_version"]
            row.status="submitted"
            s.commit()
            return jsonify(ok=True,status=row.status)

    @app.post("/api/registration/open-cabinet")
    def open_cabinet():
        available()
        from fleetai import auth
        with Session(write_engine) as s:
            row=candidate(s,True)
            candidate_guard(row)
            if row.status!="ready" or not _contract(s,row,row.contract_id):
                abort(403)
            car=auth.lock_driver_assignment(s,row.car_code)
            if not car or not _match_name(car.driver,row.full_name):
                abort(409)
            raw,driver=auth.issue_driver_link(s,row.car_code)
            if not _match_name(driver,row.full_name):
                s.rollback()
                abort(409)
            row.status="handed_off"
            _wipe(row)
            s.commit()
            response=jsonify(ok=True,url=public_url+"/d#token="+raw)
            response.delete_cookie(COOKIE,path="/",secure=True,httponly=True,samesite="Lax")
            return response
