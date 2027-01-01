"""Owner Web Push enrollment, scoped routing, and deduplication."""
import base64
from datetime import datetime, timedelta
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from dashboard import owner_push, fines
from test_dashboard_v4 import BASE, csrf_headers, fin_dash, login
from test_dashboard_ai import make_app
from test_dashboard_cabinet import setup, link, ORIGIN

enc=lambda b:base64.urlsafe_b64encode(b).decode().rstrip("=")
SUB={"endpoint":"https://web.push.apple.com/fixture", "keys":{"p256dh":enc(b"\x04"+b"x"*64),"auth":enc(b"x"*16)}}
CONFIG=dict(PUSH_PUBLIC_KEY="test",PUSH_PRIVATE_KEY="test",PUSH_SUBJECT="mailto:test@example.invalid")


def test_owner_pwa_authorization_and_revoke(fin_dash):
    calls=[]
    def sender(_app, sub, *, kind): calls.append(kind)
    app, eng, owner=setup(fin_dash, **CONFIG, OWNER_PUSH_SENDER=sender)
    anon=app.test_client()
    assert anon.get("/owner-manifest.webmanifest",base_url=BASE).json["id"]=="/"
    assert anon.get("/driver-manifest.webmanifest",base_url=BASE).json["id"]=="/d"
    assert anon.get("/owner-sw.js",base_url=BASE).status_code==200
    assert anon.get("/api/v4/owner-push",base_url=BASE).status_code==401
    driver=app.test_client()
    assert driver.post("/d/login",base_url=BASE,headers=ORIGIN,json={"ticket":link(owner)}).status_code==200
    assert driver.post("/api/v4/owner-push",base_url=BASE,headers=ORIGIN,json=SUB).status_code==401
    h=csrf_headers(owner)
    assert owner.post("/api/v4/owner-push",base_url=BASE,json=SUB).status_code==403
    assert owner.post("/api/v4/owner-push",base_url=BASE,headers=h,json={**SUB,"endpoint":"https://127.0.0.1/"}).status_code==400
    assert owner.post("/api/v4/owner-push",base_url=BASE,headers=h,json=SUB).status_code==200
    assert owner.post("/api/v4/owner-push",base_url=BASE,headers=h,json={"endpoint":SUB["endpoint"],"status":True}).json["enabled"]
    assert owner.post("/api/v4/owner-push",base_url=BASE,headers=h,json={"endpoint":SUB["endpoint"],"test":True}).status_code==200
    assert owner.post("/api/v4/owner-push",base_url=BASE,headers=h,json={"endpoint":SUB["endpoint"],"test":True}).status_code==429
    assert calls==["owner_test"]
    assert owner.post("/logout",base_url=BASE,headers=h,json={"push_endpoint":SUB["endpoint"]}).status_code==200
    assert not owner_push.has_subscriptions(eng)


def test_owner_digest_critical_fine_dedup_without_wallet_changes(fin_dash):
    app,eng,owner=setup(fin_dash,**CONFIG)
    assert owner.post("/api/v4/owner-push",base_url=BASE,headers=csrf_headers(owner),json=SUB).status_code==200
    now=datetime.now(fines.MSK).replace(hour=9,minute=5,second=0,microsecond=0)+timedelta(days=1)
    report={"alerts":[{"id":"balance:621","severity":"critical","deficit":1000,"daily_rent":2000}],"sources":{"service":True,"gps":True}}
    def load(): return report
    calls=[]
    def sender(_a,_s,*,kind): calls.append(kind)
    def run(dt): return owner_push.notify_due(app,eng,eng,load,now=dt,sender=sender)
    with eng.connect() as c:
        before=c.execute(text("SELECT count(*) FROM driver_wallet_transactions")).scalar()
    assert run(now)==1
    assert run(now+timedelta(hours=1))==0
    report["alerts"][0]["deficit"]+=2000
    assert run(now+timedelta(hours=2))==1
    assert run(now+timedelta(hours=3))==0
    with Session(eng) as s:
        s.add(fines.Fine(plate="Т621СУ716",status="draft"))
        s.commit()
    assert run(now+timedelta(hours=4))==1
    assert run(now+timedelta(hours=5))==0
    assert calls==["owner_digest","owner_critical","owner_fine"]
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM driver_wallet_transactions")).scalar()==before
    with eng.begin() as c:
        c.execute(text("UPDATE auth_owners SET password_hash='changed'"))
    assert run(now+timedelta(days=1))==0
    assert not owner_push.has_subscriptions(eng)


def test_unknown_source_preserves_previous_critical_and_period_not_urgent():
    report={"alerts":[{"id":"period:621","severity":"critical"}],"sources":{"gps":False,"service":False}}
    current,changed=owner_push._state(report,{"fleet:gps:621":0,"repairs:oil:621":0},[])
    assert current=={"fleet:gps:621":0,"repairs:oil:621":0}
    assert not changed
