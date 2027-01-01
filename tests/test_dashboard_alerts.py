"""Owner-only alert center and opt-in driver delivery; no ledger writes."""
import base64
from datetime import datetime, timedelta
from sqlalchemy import create_engine, text, event
from dashboard import alerts
from test_dashboard_cabinet import setup, link, count, ORIGIN
from test_dashboard_v4 import BASE, csrf_headers, fin_dash, login
from test_dashboard_ai import make_app

TOKEN="synthetic-alert-read-token-only-for-tests"


def test_balance_rules_pause_threshold_staleness():
    now=datetime.now(alerts.MSK)
    rows=[]
    for i,w in enumerate((300_000,100_000,-100,0,0)):
        rows.append(dict(code=str(i),driver="test",status="Работает",wallet=w,
               daily_rent=200_000,accrued_to=now.date().isoformat()))
    rows[-1]["accrued_to"]=(now.date()-timedelta(days=1)).isoformat()
    got={x["car"]:x for x in alerts.balance_rules(rows,{"3"},now)}
    assert got["0"]["level"]=="two_days" and got["1"]["level"]=="one_day"
    assert got["2"]["level"]=="negative" and got["2"]["severity"]=="critical"
    assert "3" not in got and "driver" not in got["4"]


def test_owner_center_scoped_read_token_and_settings(fin_dash):
    app=make_app(fin_dash.engine_url, ALERTS_READ_TOKEN=TOKEN)
    owner=app.test_client();login(owner)
    anon=app.test_client()
    assert anon.get("/api/v4/alerts",base_url=BASE).status_code==401
    assert anon.get("/api/integrations/alerts/v1/summary",base_url=BASE).status_code==403
    assert anon.get("/api/v4/alerts/settings",base_url=BASE).status_code==401
    assert owner.get("/api/v4/alerts/settings",base_url=BASE).json["settings"]==alerts.DEFAULTS
    h=csrf_headers(owner)
    assert owner.post("/api/v4/alerts/settings",base_url=BASE,json={"data":{"balance":False}}).status_code==403
    assert owner.post("/api/v4/alerts/settings",base_url=BASE,headers=h,json={"data":{"balance":False}}).status_code==200
    assert owner.get("/api/v4/alerts/settings",base_url=BASE).json["settings"]["balance"] is False
    due=(datetime.now(alerts.MSK).date()+timedelta(days=3)).isoformat()
    body={"data":{"car":"621","kind":"insurance","label":"Synthetic OSAGO","due_date":due}}
    assert owner.post("/api/v4/alerts/deadlines",base_url=BASE,headers=h,json=body).status_code==200
    report=owner.get("/api/v4/alerts",base_url=BASE).get_json()
    assert report["settings"]["balance"] is False
    assert any("Synthetic OSAGO" in a["title"] for a in report["alerts"])
    res=anon.get("/api/integrations/alerts/v1/summary",base_url=BASE,headers={"Authorization":"Bearer "+TOKEN})
    assert res.status_code==200
    assert set(res.get_json())=={"ok","alerts","generated_at","sources"}
    assert "Сергей" not in res.get_data(as_text=True)
    assert anon.get("/api/v4/fleet",base_url=BASE,headers={"Authorization":"Bearer "+TOKEN}).status_code==401
    assert anon.post("/api/v4/alerts/settings",base_url=BASE,headers={"Authorization":"Bearer "+TOKEN},json={"data":{"fleet":False}}).status_code==401
    did=report["deadlines"][0]["id"]
    assert owner.post(f"/api/v4/alerts/deadlines/{did}/delete",base_url=BASE,headers=h,json={}).status_code==200


def test_driver_new_alerts_enrollment_dedup_and_pause(fin_dash):
    app,eng,owner=setup(fin_dash,PUSH_PUBLIC_KEY="test",PUSH_PRIVATE_KEY="test",PUSH_SUBJECT="https://example.invalid")
    now=datetime.now(alerts.MSK).replace(hour=10,minute=0,second=0,microsecond=0)
    with eng.begin() as c:
        c.execute(text("UPDATE cars SET daily_rent=2000,weekly_payment=14000 WHERE code='621'"))
        c.execute(text("INSERT INTO driver_wallet_transactions (driver_name,car_code,amount,transaction_type,source,comment,date) "
                       "VALUES ('Сергей','621',-2000,'daily_rent','system',:msg,:dt)"),
                  {"msg":"DAILY_RENT:"+now.date().isoformat(),"dt":now.replace(tzinfo=None)})
    driver=app.test_client()
    assert driver.post("/d/login",base_url=BASE,headers=ORIGIN,json={"ticket":link(owner)}).status_code==200
    me=driver.get("/api/d/me",base_url=BASE).get_json()
    assert me["alerts"][0]["signature"]=="one_day"
    h={**ORIGIN,"X-CSRF":me["csrf"]}
    enc=lambda b:base64.urlsafe_b64encode(b).decode().rstrip("=")
    valid={"endpoint":"https://fcm.googleapis.com/fcm/send/newfixture","keys":{"p256dh":enc(b"\x04"+b"x"*64),"auth":enc(b"x"*16)}}
    assert driver.post("/api/d/push",base_url=BASE,headers=h,json=valid).status_code==200
    # Existing fine-only devices must not get a misleading balance notification.
    calls=[]
    def sender(_app,sub,*,kind):
        calls.append((kind,sub.car_code))
    assert alerts.notify_drivers(app,eng,{},now=now,sender=sender)==0
    assert driver.post("/api/d/push",base_url=BASE,headers=h,json={**valid,"alerts_v2":True}).status_code==200
    n=count(eng,"driver_wallet_transactions")
    assert alerts.notify_drivers(app,eng,{},now=now,sender=sender)==1
    assert alerts.notify_drivers(app,eng,{},now=now+timedelta(hours=1),sender=sender)==0
    assert count(eng,"driver_wallet_transactions")==n
    with eng.begin() as c:
        c.execute(text("INSERT INTO driver_wallet_transactions (driver_name,car_code,amount,transaction_type,source,comment,date) "
                       "VALUES ('Сергей','621',-2000,'fine','admin','synthetic',:dt)"),{"dt":now.replace(tzinfo=None)})
    assert alerts.notify_drivers(app,eng,{},now=now+timedelta(hours=2),sender=sender)==1
    with eng.begin() as c:
        c.execute(text("UPDATE cars SET status='На ремонте' WHERE code='621'"))
        c.execute(text("INSERT INTO driver_wallet_transactions (driver_name,car_code,amount,transaction_type,source,comment,date) "
                       "VALUES ('Сергей','621',5000,'bank_payment','bank','credited',:dt)"),{"dt":now.replace(tzinfo=None)})
    assert driver.get("/api/d/me",base_url=BASE).get_json()["alerts"]==[]
    assert alerts.notify_drivers(app,eng,{},now=now+timedelta(hours=3),sender=sender)==1
    assert calls==[("balance","621"),("balance","621"),("payment","621")]
    owner.post("/api/v4/cars/621/driver-link/revoke",base_url=BASE,headers=csrf_headers(owner),json={"data":{}})
    assert alerts.notify_drivers(app,eng,{},now=now+timedelta(hours=4),sender=sender)==0


def test_alerts_storage_uses_write_engine(fin_dash,monkeypatch):
    from dashboard import data
    read=create_engine(fin_dash.engine_url)
    @event.listens_for(read,"connect")
    def readonly(dbapi_conn,_):dbapi_conn.execute("PRAGMA query_only=ON")
    monkeypatch.setattr(data,"make_engine",lambda _:read)
    with create_engine(fin_dash.engine_url).begin() as c:
        for t in ("dashboard_alert_settings","dashboard_alert_deadlines","dashboard_driver_alert_state"):
            c.execute(text("DROP TABLE "+t))
    app=make_app(fin_dash.engine_url)
    owner=app.test_client();login(owner)
    assert owner.get("/api/v4/alerts",base_url=BASE).status_code==200
    assert owner.post("/api/v4/alerts/settings",base_url=BASE,headers=csrf_headers(owner),
                      json={"data":{"balance":False}}).status_code==200
