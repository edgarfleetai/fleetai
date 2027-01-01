"""Fines are independent of rent, are published only by owner, and private per assignment."""
import base64
from datetime import datetime, timedelta
from sqlalchemy import text
from test_dashboard_cabinet import setup, link, count, ORIGIN
from test_dashboard_v4 import BASE, csrf_headers, fin_dash  # fixture
from dashboard import fines

DETAILS = dict(uin="12345678901234567890", amount=56250, violation_at="2026-01-01T10:00",
               due_date="2027-01-03", reason="Нарушение ПДД", verified_driver="Сергей", confirmed=True)
SOURCE = dict(plate="T621CY716", source_id="gmail:notice-1", notice_date="2026-01-02")
TOKEN = "fixture-fines-intake-token-not-production"


def driver(app, owner, code="621"):
    d = app.test_client()
    assert d.post("/d/login", base_url=BASE, headers=ORIGIN, json={"ticket": link(owner, code)}).status_code == 200
    return d


def create(owner, data=SOURCE):
    r = owner.post("/api/v4/fines", base_url=BASE, headers=csrf_headers(owner), json={"data": data})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["fine"]["id"]


def publish(owner, fid, details=DETAILS):
    return owner.post(f"/api/v4/fines/{fid}/publish", base_url=BASE,
                      headers=csrf_headers(owner), json={"data": details})


def test_intake_dedup_and_publish_scoped_to_driver(fin_dash):
    app, eng, owner = setup(fin_dash, FINE_INTAKE_TOKEN=TOKEN)
    anonymous=app.test_client()
    assert anonymous.get("/api/v4/fines", base_url=BASE).status_code == 401
    assert anonymous.post("/api/integrations/fines/v1/intake", base_url=BASE, json=SOURCE).status_code == 403
    hdr={"Authorization":"Bearer "+TOKEN}
    result=anonymous.post("/api/integrations/fines/v1/intake", base_url=BASE, headers=hdr, json=SOURCE).get_json()
    fid=result["fine"]["id"]
    assert result["created"] and result["fine"]["status"]=="draft"
    repeat=anonymous.post("/api/integrations/fines/v1/intake", base_url=BASE, headers=hdr, json=SOURCE).get_json()
    assert repeat["fine"]["id"]==fid and not repeat["created"]
    assert anonymous.post(f"/api/v4/fines/{fid}/publish", base_url=BASE, headers=hdr, json={"data":DETAILS}).status_code==401
    d=driver(app,owner)
    other=driver(app,owner,"897")
    wallet=count(eng,"driver_wallet_transactions")
    assert d.get("/api/d/me",base_url=BASE).get_json()["fines"]==[]
    assert publish(owner,fid,{**DETAILS,"verified_driver":"Иван"}).status_code==409
    assert publish(owner,fid,{**DETAILS,"confirmed":False}).status_code==409
    assert publish(owner,fid,{**DETAILS,"amount":None}).status_code==400
    assert publish(owner,fid).status_code==200
    assert d.get("/api/d/me",base_url=BASE).get_json()["fines"][0]["amount"]==56250
    assert other.get("/api/d/me",base_url=BASE).get_json()["fines"]==[]
    assert count(eng,"driver_wallet_transactions")==wallet
    fid2=create(owner,{**SOURCE,"source_id":"gmail:notice-2"})
    assert publish(owner,fid2).status_code==409  # duplicate UIN


def test_driver_payment_report_not_confirmation_and_revoked_access(fin_dash):
    app,eng,owner=setup(fin_dash)
    d=driver(app,owner)
    fid=create(owner)
    assert publish(owner,fid).status_code==200
    me=d.get("/api/d/me",base_url=BASE).get_json()
    hdr={**ORIGIN,"X-CSRF":me["csrf"]}
    assert d.post(f"/api/d/fines/{fid}/reported",base_url=BASE,headers=ORIGIN).status_code==403
    assert d.post(f"/api/d/fines/{fid}/reported",base_url=BASE,headers=hdr).status_code==200
    assert d.get("/api/d/me",base_url=BASE).get_json()["fines"][0]["status"]=="reported"
    owner.post(f"/api/v4/fines/{fid}/paid",base_url=BASE,headers=csrf_headers(owner),json={})
    assert d.get("/api/d/me",base_url=BASE).get_json()["fines"][0]["status"]=="paid"
    owner.post("/api/v4/cars/621/driver-link/revoke",base_url=BASE,headers=csrf_headers(owner),json={"data":{}})
    assert d.get("/api/d/me",base_url=BASE).status_code==401
    # Same driver with new link still sees their own fines.
    fresh=driver(app,owner)
    assert fresh.get("/api/d/me",base_url=BASE).get_json()["fines"][0]["status"]=="paid"
    from fleetai.auth import revoke_driver_access
    from sqlalchemy.orm import Session
    with Session(eng) as s:
        revoke_driver_access(s, "621")
        s.execute(text("UPDATE cars SET driver='Новый водитель' WHERE code='621'"))
        s.commit()
    assert fresh.get("/api/d/me",base_url=BASE).status_code==401
    assert driver(app,owner).get("/api/d/me",base_url=BASE).get_json()["fines"]==[]


def test_push_opt_in_dedup_stops_after_payment_and_reassignment(fin_dash):
    app,eng,owner=setup(fin_dash,PUSH_PUBLIC_KEY="test",PUSH_PRIVATE_KEY="test",PUSH_SUBJECT="mailto:test@example.invalid")
    d=driver(app,owner)
    me=d.get("/api/d/me",base_url=BASE).get_json()
    hdr={**ORIGIN,"X-CSRF":me["csrf"]}
    enc=lambda b:base64.urlsafe_b64encode(b).decode().rstrip("=")
    valid={"endpoint":"https://fcm.googleapis.com/fcm/send/fixture","keys":{"p256dh":enc(b"\x04"+b"x"*64),"auth":enc(b"x"*16)}}
    assert d.post("/api/d/push",base_url=BASE,headers=ORIGIN,json=valid).status_code==403
    assert d.post("/api/d/push",base_url=BASE,headers=hdr,json={**valid,"endpoint":"https://127.0.0.1/"}).status_code==400
    assert d.post("/api/d/push",base_url=BASE,headers=hdr,json=valid).status_code==200
    fid=create(owner)
    assert publish(owner,fid).status_code==200
    calls=[]
    def sender(_app, sub):
        calls.append(sub.car_code)
    now=datetime.now(fines.MSK).replace(hour=10,minute=0,second=0,microsecond=0)
    assert fines.notify_due(app,eng,now=now,sender=sender)==1
    assert fines.notify_due(app,eng,now=now+timedelta(hours=1),sender=sender)==0
    assert fines.notify_due(app,eng,now=now+timedelta(days=1),sender=sender)==1
    owner.post(f"/api/v4/fines/{fid}/paid",base_url=BASE,headers=csrf_headers(owner),json={})
    assert fines.notify_due(app,eng,now=now+timedelta(days=2),sender=sender)==0
    fid2=create(owner,{**SOURCE,"source_id":"gmail:n2"})
    assert publish(owner,fid2,{**DETAILS,"uin":"12345678901234567891"}).status_code==200
    owner.post("/api/v4/cars/621/driver-link/revoke",base_url=BASE,headers=csrf_headers(owner),json={"data":{}})
    assert fines.notify_due(app,eng,now=now+timedelta(days=3),sender=sender)==0
    assert calls==["621","621"]


def test_manifest_and_page(fin_dash):
    c=fin_dash.test_client()
    m=c.get("/driver-manifest.webmanifest",base_url=BASE)
    assert m.mimetype=="application/manifest+json" and m.get_json()["start_url"]=="/d"
    assert c.get("/driver-sw.js",base_url=BASE).headers["Service-Worker-Allowed"]=="/d"
    assert b"driver-manifest.webmanifest" in c.get("/d",base_url=BASE).data


def test_dashboard_fines_never_write_through_read_only_engine(fin_dash, monkeypatch):
    """Match production: the dashboard engine's transactions are explicitly read-only."""
    from sqlalchemy import create_engine, event
    from dashboard import data
    from test_dashboard_ai import make_app
    from test_dashboard_v4 import login
    read = create_engine(fin_dash.engine_url)
    @event.listens_for(read, "connect")
    def readonly(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA query_only=ON")
    monkeypatch.setattr(data, "make_engine", lambda url: read)
    # Force the startup to exercise DDL; the fixture created these tables already.
    with create_engine(fin_dash.engine_url).begin() as c:
        c.execute(text("DROP TABLE dashboard_fine_push_subscriptions"))
        c.execute(text("DROP TABLE dashboard_fines"))
    app = make_app(fin_dash.engine_url, PUSH_PUBLIC_KEY="test", PUSH_PRIVATE_KEY="test",
                   PUSH_SUBJECT="https://example.invalid")
    owner = app.test_client()
    login(owner)
    fid = create(owner)
    assert publish(owner, fid).status_code == 200
    assert owner.get("/api/v4/fines", base_url=BASE).get_json()["fines"][0]["id"] == fid
    d = driver(app, owner)
    me = d.get("/api/d/me", base_url=BASE).get_json()
    assert me["fines"][0]["id"] == fid
    assert d.post(f"/api/d/fines/{fid}/reported", base_url=BASE,
                  headers={**ORIGIN, "X-CSRF":me["csrf"]}).status_code == 200


def test_fine_storage_failure_keeps_dashboard_and_cabinet_working(fin_dash, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from test_dashboard_ai import make_app
    from test_dashboard_v4 import login
    def fail(*args):
        raise OperationalError("DDL", {}, RuntimeError("no permissions"))
    monkeypatch.setattr(fines, "setup", fail)
    app = make_app(fin_dash.engine_url)
    owner = app.test_client()
    login(owner)
    assert owner.get("/api/v4/fleet", base_url=BASE).status_code == 200
    assert owner.get("/api/v4/fines", base_url=BASE).status_code == 503
    d = driver(app, owner)
    me = d.get("/api/d/me", base_url=BASE).get_json()
    assert me["ok"] and not me["push_ready"] and me["fines"] == []
