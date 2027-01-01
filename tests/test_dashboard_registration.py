"""Registration staging tests: real state transitions, no actual PII or finance mutation."""
from sqlalchemy import create_engine, text, inspect
from test_dashboard_ai import make_app
from test_dashboard_v4 import BASE, csrf_headers, fin_dash, login
from test_dashboard_cabinet import ORIGIN, count
from test_dashboard_contracts import RU


READY=dict(REGISTRATION_READY=True,REGISTRATION_DATA_REGION="RU",
           REGISTRATION_NOTICE_VERSION="test-notice-1",REGISTRATION_NOTICE_TEXT="Test-only notice")


def test_registration_disabled_without_all_attestations(fin_dash):
    app=make_app(fin_dash.engine_url,REGISTRATION_READY=True,REGISTRATION_DATA_REGION="US",
                 REGISTRATION_NOTICE_TEXT="Example",REGISTRATION_NOTICE_VERSION="1")
    c=app.test_client()
    assert c.get("/d/register",base_url=BASE).status_code==503
    assert not inspect(create_engine(fin_dash.engine_url)).has_table("dashboard_driver_applications")


def test_registration_full_handoff_only_after_owner_and_real_signed_contract(fin_dash):
    app=make_app(fin_dash.engine_url,**READY)
    eng=create_engine(fin_dash.engine_url)
    with eng.begin() as c:
        c.execute(text("UPDATE cars SET driver='', status='Свободна' WHERE code='897'"))
    owner=app.test_client();login(owner)
    owner_headers=csrf_headers(owner)
    anon=app.test_client()
    assert anon.get("/registrations",base_url=BASE).status_code==401
    assert anon.get("/api/v4/registrations",base_url=BASE).status_code==401
    assert anon.get("/d/register",base_url=BASE).status_code==200
    assert owner.post("/api/v4/registrations/invite",base_url=BASE,json={"car_code":"897"}).status_code==403
    created=owner.post("/api/v4/registrations/invite",base_url=BASE,headers=owner_headers,json={"car_code":"897"}).json
    raw=created["url"].split("#invite=")[1]
    assert owner.post("/api/v4/registrations/invite",base_url=BASE,headers=owner_headers,json={"car_code":"897"}).status_code==409
    assert anon.post("/api/registration/claim",base_url=BASE,headers={"Origin":"https://evil.invalid"},json={"invite":raw}).status_code==403
    assert anon.post("/api/registration/claim",base_url=BASE,headers=ORIGIN,json={"invite":raw}).status_code==200
    assert app.test_client().post("/api/registration/claim",base_url=BASE,headers=ORIGIN,json={"invite":raw}).status_code==401
    current=anon.get("/api/registration/me",base_url=BASE).json
    h={**ORIGIN,"X-CSRF":current["csrf"]}
    payload=dict(full_name=RU["driver_name"],phone=RU["phone"],secondary_phone="",acknowledged=True,notice_version="test-notice-1")
    assert anon.post("/api/registration/submit",base_url=BASE,headers=h,json={**payload,"passport_number":"synthetic"}).status_code==400
    assert anon.post("/api/registration/submit",base_url=BASE,headers=ORIGIN,json=payload).status_code==403
    assert anon.post("/api/registration/submit",base_url=BASE,headers=h,json=payload).status_code==200
    wallet=count(eng,"driver_wallet_transactions")
    rows=owner.get("/api/v4/registrations",base_url=BASE).json["applications"]
    ident=rows[0]["id"]
    assert rows[0]["status"]=="submitted" and rows[0]["phone"]=="+79001112233"
    assert anon.post("/api/registration/open-cabinet",base_url=BASE,headers=h,json={}).status_code==403
    assert owner.post(f"/api/v4/registrations/{ident}/verify",base_url=BASE,headers=owner_headers,json={}).status_code==409
    assert owner.post(f"/api/v4/registrations/{ident}/verify",base_url=BASE,headers=owner_headers,json={"originals_checked":True}).status_code==200
    assert owner.post(f"/api/v4/registrations/{ident}/activate",base_url=BASE,headers=owner_headers,json={"handover_confirmed":True,"contract_id":"missing"}).status_code==409
    cid=owner.post("/api/v4/contracts",base_url=BASE,headers=owner_headers,json={"data":RU}).json["id"]
    assert owner.post(f"/api/v4/registrations/{ident}/activate",base_url=BASE,headers=owner_headers,json={"handover_confirmed":True,"contract_id":cid}).status_code==409
    assert owner.post(f"/api/v4/contracts/{cid}/signed",base_url=BASE,headers=owner_headers,json={"data":{}}).status_code==200
    assert owner.post(f"/api/v4/registrations/{ident}/activate",base_url=BASE,headers=owner_headers,json={"handover_confirmed":True,"contract_id":cid}).status_code==409
    # Owner assignment is a separate real workflow; the application must not assign.
    with eng.begin() as c:
        assert not c.execute(text("SELECT driver FROM cars WHERE code='897'")).scalar()
        c.execute(text("UPDATE cars SET driver=:d WHERE code='897'"),{"d":RU["driver_name"]})
    assert owner.post(f"/api/v4/registrations/{ident}/activate",base_url=BASE,headers=owner_headers,json={"handover_confirmed":True,"contract_id":cid}).status_code==200
    handoff=anon.post("/api/registration/open-cabinet",base_url=BASE,headers=h,json={})
    assert handoff.status_code==200,handoff.get_data(as_text=True)
    ticket=handoff.json["url"].split("#token=")[1]
    assert anon.post("/api/registration/open-cabinet",base_url=BASE,headers=h,json={}).status_code==401
    assert anon.post("/d/login",base_url=BASE,headers=ORIGIN,json={"ticket":ticket}).status_code==200
    assert anon.get("/api/d/me",base_url=BASE).json["car"]["code"]=="897"
    assert count(eng,"driver_wallet_transactions")==wallet
    rows=owner.get("/api/v4/registrations",base_url=BASE).json["applications"]
    assert rows[0]["status"]=="handed_off" and not rows[0]["full_name"] and not rows[0]["phone"]

def test_rejection_and_expiration_purge_contact_data(fin_dash):
    from dashboard import registration
    app=make_app(fin_dash.engine_url,**READY)
    eng=create_engine(fin_dash.engine_url)
    with eng.begin() as c:
        c.execute(text("UPDATE cars SET driver='', status='Свободна' WHERE code='897'"))
    owner=app.test_client();login(owner);h=csrf_headers(owner)
    a=owner.post("/api/v4/registrations/invite",base_url=BASE,headers=h,json={"car_code":"897"}).json
    anon=app.test_client()
    anon.post("/api/registration/claim",base_url=BASE,headers=ORIGIN,json={"invite":a["url"].split("#invite=")[1]})
    csrf=anon.get("/api/registration/me",base_url=BASE).json["csrf"]
    anon.post("/api/registration/submit",base_url=BASE,headers={**ORIGIN,"X-CSRF":csrf},
              json=dict(full_name="Иванов Тестовый",phone="+70000000001",secondary_phone="",acknowledged=True,notice_version="test-notice-1"))
    ident=owner.get("/api/v4/registrations",base_url=BASE).json["applications"][0]["id"]
    assert owner.post(f"/api/v4/registrations/{ident}/reject",base_url=BASE,headers=h,json={}).status_code==200
    view=anon.get("/api/registration/me",base_url=BASE).json
    assert view["status"]=="rejected" and view["full_name"]==view["phone"]==""
    with eng.begin() as c:
        c.execute(text("UPDATE dashboard_driver_applications SET expires_at=0"))
    assert registration.purge_expired(eng)==1
    assert anon.get("/api/registration/me",base_url=BASE).status_code==401
