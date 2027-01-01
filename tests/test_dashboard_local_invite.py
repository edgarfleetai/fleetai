from sqlalchemy import create_engine,text
from test_dashboard_ai import make_app
from test_dashboard_v4 import BASE,csrf_headers,fin_dash,login
from test_dashboard_cabinet import ORIGIN,count

REAL=dict(LOCAL_SIGNING_READY=True,LOCAL_SIGNING_REGION="RU",
          LOCAL_SIGNING_RULES_APPROVED=True,LOCAL_SIGNING_SINGLE_WORKER=True)

def setup(fin_dash, cfg, code):
    app=make_app(fin_dash.engine_url,**cfg);o=app.test_client();d=app.test_client();login(o)
    url="/contract-local/owner/invite"
    assert d.post(url,base_url=BASE,headers=ORIGIN,json={"car_code":code}).status_code==401
    r=o.post(url,base_url=BASE,headers=csrf_headers(o),json={"car_code":code});assert r.status_code==200,r.get_data(as_text=True)
    rules=d.get("/contract-local/signing-status",base_url=BASE).json["rules"]
    return app,o,d,r.json["invite"],rules

def issue(o,token,purpose,nonce,rules,ok=True):
    return o.post("/contract-local/owner/issue",base_url=BASE,headers=csrf_headers(o),json={
        "digest":"a"*64,"nonce":nonce,"originals_checked":True,"approved_document":True,"rules":rules,"invite":token,"purpose":purpose})

def confirm(d,token,purpose,nonce,rules,code):
    return d.post("/contract-local/sign",base_url=BASE,headers=ORIGIN,json={
        "digest":"a"*64,"nonce":nonce,"code":code,"accepted_document":True,"rules":rules,"invite":token,"purpose":purpose})

def test_single_preview_invitation_never_creates_real_ticket(fin_dash):
    app,o,d,token,rules=setup(fin_dash,{"LOCAL_SIGNING_PREVIEW":True},"621")
    eng=create_engine(fin_dash.engine_url);tickets=count(eng,"auth_driver_tickets");wallet=count(eng,"driver_wallet_transactions")
    assert issue(o,token,"handover","1"*32,rules).status_code==409
    c=issue(o,token,"contract","2"*32,rules).json["code"]
    assert confirm(d,"A"*32,"contract","2"*32,rules,c).status_code==403
    r=confirm(d,token,"contract","2"*32,rules,c);assert r.status_code==200 and r.json["cabinet_url"] is None
    h=issue(o,token,"handover","3"*32,rules).json["code"]
    r=confirm(d,token,"handover","3"*32,rules,h);assert r.status_code==200 and r.json["cabinet_url"]=="/d/demo#cabinet"
    assert confirm(d,token,"handover","3"*32,rules,h).status_code==409
    assert count(eng,"auth_driver_tickets")==tickets and count(eng,"driver_wallet_transactions")==wallet

def test_real_preapproved_current_assignment_one_link_to_cabinet(fin_dash):
    app,o,d,token,rules=setup(fin_dash,REAL,"621")
    eng=create_engine(fin_dash.engine_url);wallet=count(eng,"driver_wallet_transactions")
    c=issue(o,token,"contract","2"*32,rules).json["code"]
    assert confirm(d,token,"contract","2"*32,rules,c).json["cabinet_url"] is None
    h=issue(o,token,"handover","3"*32,rules).json["code"]
    r=confirm(d,token,"handover","3"*32,rules,h);assert r.ok if hasattr(r,"ok") else r.status_code==200
    ticket=r.json["cabinet_url"].split("#token=")[1]
    assert d.post("/d/login",base_url=BASE,headers=ORIGIN,json={"ticket":ticket}).status_code==200
    assert d.get("/api/d/me",base_url=BASE).json["car"]["code"]=="621"
    assert app.test_client().post("/d/login",base_url=BASE,headers=ORIGIN,json={"ticket":ticket}).status_code==401
    assert count(eng,"driver_wallet_transactions")==wallet

def test_moved_assignment_blocks_invitation(fin_dash):
    app,o,d,token,rules=setup(fin_dash,REAL,"621");eng=create_engine(fin_dash.engine_url)
    c=issue(o,token,"contract","2"*32,rules).json["code"]
    assert confirm(d,token,"contract","2"*32,rules,c).status_code==200
    with eng.begin() as s:s.execute(text("UPDATE cars SET driver='NEW' WHERE code='621'"))
    h=issue(o,token,"handover","3"*32,rules).json["code"]
    assert confirm(d,token,"handover","3"*32,rules,h).status_code==409

def test_generic_preview_catalog_selects_car_and_completes_without_ledger(fin_dash):
    app=make_app(fin_dash.engine_url,LOCAL_SIGNING_PREVIEW=True)
    o=app.test_client();d=app.test_client();login(o);eng=create_engine(fin_dash.engine_url)
    wallet=count(eng,"driver_wallet_transactions");tickets=count(eng,"auth_driver_tickets")
    rows=d.get("/contract-local/catalog",base_url=BASE).json["cars"]
    assert rows and all(set(x)=={"id","model","daily","weekly","preview"} for x in rows)
    selection=d.post("/contract-local/select-car",base_url=BASE,headers=ORIGIN,json={"id":rows[0]["id"]}).json
    token=selection["invite"]
    rules=d.get("/contract-local/signing-status",base_url=BASE).json["rules"]
    assert selection["preview"] and selection["car"]=="DEMO-RIO"
    response=issue(o,token,"contract","2"*32,rules);assert response.status_code==200
    assert confirm(d,token,"contract","2"*32,rules,response.json["code"]).status_code==200
    response=issue(o,token,"handover","3"*32,rules);assert response.status_code==200
    assert confirm(d,token,"handover","3"*32,rules,response.json["code"]).json["cabinet_url"]=="/d/demo#cabinet"
    assert count(eng,"driver_wallet_transactions")==wallet and count(eng,"auth_driver_tickets")==tickets

def test_preview_photoact_needs_only_confirmed_contract_and_preserves_receipt(fin_dash):
    app,o,d,token,rules=setup(fin_dash,{"LOCAL_SIGNING_PREVIEW":True},"621")
    eng=create_engine(fin_dash.engine_url);wallet=count(eng,"driver_wallet_transactions");tickets=count(eng,"auth_driver_tickets")
    url="/contract-local/preview-photoact"
    data={"digest":"f"*64,"invite":token,"contract_nonce":"2"*32,"accepted_document":True}
    def complete(data):return d.post(url,base_url=BASE,headers=ORIGIN,json=data)
    assert complete(data).status_code==409
    c=issue(o,token,"contract","2"*32,rules).json["code"]
    assert confirm(d,token,"contract","2"*32,rules,c).status_code==200
    assert complete({**data,"contract_nonce":"3"*32}).status_code==409
    assert complete({**data,"accepted_document":False}).status_code==400
    assert complete({**data,"photo":"not allowed"}).status_code==400
    result=complete(data);assert result.status_code==200
    receipt=result.json["receipt"]
    assert result.json["cabinet_url"]=="/d/demo#cabinet" and receipt["kind"]=="test-only-photo-check"
    assert o.post("/contract-local/owner/verify",base_url=BASE,headers=csrf_headers(o),json={"digest":data["digest"],"receipt":receipt}).json["valid"]
    assert complete(data).json==result.json  # retry is idempotent
    assert complete({**data,"digest":"e"*64}).status_code==409
    assert count(eng,"driver_wallet_transactions")==wallet and count(eng,"auth_driver_tickets")==tickets

def test_photoact_without_second_code_cannot_open_real_cabinet(fin_dash):
    app,o,d,token,rules=setup(fin_dash,REAL,"621")
    c=issue(o,token,"contract","2"*32,rules).json["code"]
    assert confirm(d,token,"contract","2"*32,rules,c).status_code==200
    assert d.post("/contract-local/preview-photoact",base_url=BASE,headers=ORIGIN,json={"digest":"f"*64,"invite":token,"contract_nonce":"2"*32,"accepted_document":True}).status_code==503

def test_real_catalog_filters_nonfree_and_reserves_one_selection(fin_dash):
    eng=create_engine(fin_dash.engine_url)
    with eng.begin() as s:s.execute(text("UPDATE cars SET driver='', status='Свободна', daily_rent=1857 WHERE code='897'"))
    app=make_app(fin_dash.engine_url,**REAL);d=app.test_client();o=app.test_client();login(o)
    rows=d.get("/contract-local/catalog",base_url=BASE).json["cars"]
    assert rows
    assert all(set(x)=={"id","model","daily","weekly","preview"} for x in rows)
    item=rows[0]["id"]
    sel=d.post("/contract-local/select-car",base_url=BASE,headers=ORIGIN,json={"id":item})
    assert sel.status_code==200,sel.get_data(as_text=True)
    assert d.post("/contract-local/select-car",base_url=BASE,headers=ORIGIN,json={"id":item}).status_code==409
    s=sel.json;token=s["invite"];rules=d.get("/contract-local/signing-status",base_url=BASE).json["rules"]
    assert issue(o,token,"contract","2"*32,rules).status_code==400
    data={"digest":"a"*64,"nonce":"2"*32,"originals_checked":True,"approved_document":True,"rules":rules,"invite":token,"purpose":"contract",
          "assignment_name":"","assignment_approved":True}
    reply=o.post("/contract-local/owner/issue",base_url=BASE,headers=csrf_headers(o),json=data)
    assert reply.status_code==200
    assert confirm(d,token,"contract","2"*32,rules,reply.json["code"]).status_code==200
    assert issue(o,token,"handover","3"*32,rules).status_code==409
    # Owner explicitly authorizes one-code assignment, not a second handover code.
    w=count(eng,"driver_wallet_transactions")
    result=d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":token,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True})
    assert result.status_code==200,result.get_data(as_text=True)
    assert d.post("/d/login",base_url=BASE,headers=ORIGIN,json={"ticket":result.json["cabinet_url"].split("#token=")[1]}).status_code==200
    assert count(eng,"driver_wallet_transactions")==w+1


def prepare_real_public_handover(fin_dash, name="Synthetic New Driver"):
    eng=create_engine(fin_dash.engine_url)
    with eng.begin() as s:
        s.execute(text("UPDATE cars SET driver='', status='Свободна', daily_rent=1857, weekly_payment=13000, driver_deposit=0 WHERE code='897'"))
    app=make_app(fin_dash.engine_url,**REAL);d=app.test_client();o=app.test_client();login(o)
    row=d.get("/contract-local/catalog",base_url=BASE).json["cars"][0]
    selection=d.post("/contract-local/select-car",base_url=BASE,headers=ORIGIN,json={"id":row["id"]}).json
    token=selection["invite"];rules=d.get("/contract-local/signing-status",base_url=BASE).json["rules"]
    data={"digest":"a"*64,"nonce":"2"*32,"originals_checked":True,"approved_document":True,"rules":rules,"invite":token,"purpose":"contract",
          "assignment_name":name,"assignment_approved":True}
    assert d.post("/contract-local/owner/issue",base_url=BASE,headers=ORIGIN,json=data).status_code==401
    issue_code=o.post("/contract-local/owner/issue",base_url=BASE,headers=csrf_headers(o),json=data)
    assert issue_code.status_code==200,issue_code.get_data(as_text=True)
    assert confirm(d,token,"contract","2"*32,rules,issue_code.json["code"]).status_code==200
    return app,o,d,eng,token

def test_real_public_one_code_assigns_only_after_photoact_and_preserves_tariff(fin_dash):
    app,o,d,eng,token=prepare_real_public_handover(fin_dash)
    with eng.connect() as c:
        assert c.execute(text("SELECT driver,status FROM cars WHERE code='897'")).one()==("", "Свободна")
    wallet=count(eng,"driver_wallet_transactions");tickets=count(eng,"auth_driver_tickets")
    payload={"invite":token,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True}
    url="/contract-local/real-photoact"
    assert d.post(url,base_url=BASE,headers=ORIGIN,json={**payload,"contract_nonce":"9"*32}).status_code==409
    resp=d.post(url,base_url=BASE,headers=ORIGIN,json=payload)
    assert resp.status_code==200,resp.get_data(as_text=True)
    assert d.post(url,base_url=BASE,headers=ORIGIN,json=payload).json==resp.json
    assert d.post(url,base_url=BASE,headers=ORIGIN,json={**payload,"digest":"a"*64}).status_code==409
    assert resp.json["receipt"]["kind"]=="driver-photo-check-evidence"
    assert o.post("/contract-local/owner/verify",base_url=BASE,headers=csrf_headers(o),json={"digest":payload["digest"],"receipt":resp.json["receipt"]}).json["valid"]
    with eng.connect() as c:
        assert c.execute(text("SELECT driver,status,daily_rent,weekly_payment FROM cars WHERE code='897'")).one()==("Synthetic New Driver","Работает",1857,13000)
        assert c.execute(text("SELECT SUM(amount) FROM driver_wallet_transactions WHERE car_code='897'")).scalar()==0
        assert c.execute(text("SELECT COUNT(*) FROM driver_wallet_transactions WHERE car_code='897' AND comment LIKE 'V7_START:%'")).scalar()==1
    assert count(eng,"driver_wallet_transactions")==wallet+1
    assert count(eng,"auth_driver_tickets")==tickets+1
    assert d.post("/d/login",base_url=BASE,headers=ORIGIN,json={"ticket":resp.json["cabinet_url"].split("#token=")[1]}).status_code==200
    info=d.get("/api/d/me",base_url=BASE).json
    assert info["car"]["code"]=="897"

def test_real_public_one_code_rejects_reassigned_car(fin_dash):
    _,_,d,eng,token=prepare_real_public_handover(fin_dash)
    with eng.begin() as c:c.execute(text("UPDATE cars SET driver='Different driver',status='Работает' WHERE code='897'"))
    wallet=count(eng,"driver_wallet_transactions");tickets=count(eng,"auth_driver_tickets")
    resp=d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":token,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True})
    assert resp.status_code==409
    assert count(eng,"driver_wallet_transactions")==wallet and count(eng,"auth_driver_tickets")==tickets

def test_real_public_one_code_rejects_unsettled_deposit(fin_dash):
    _,_,d,eng,token=prepare_real_public_handover(fin_dash)
    with eng.begin() as c:c.execute(text("UPDATE cars SET driver_deposit=5000 WHERE code='897'"))
    wallet=count(eng,"driver_wallet_transactions");tickets=count(eng,"auth_driver_tickets")
    resp=d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":token,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True})
    assert resp.status_code==409
    with eng.connect() as c:assert c.execute(text("SELECT driver,driver_deposit FROM cars WHERE code='897'")).one()==("",5000)
    assert count(eng,"driver_wallet_transactions")==wallet and count(eng,"auth_driver_tickets")==tickets

def test_real_public_one_code_rejects_residual_wallet(fin_dash):
    _,_,d,eng,token=prepare_real_public_handover(fin_dash)
    with eng.begin() as c:
        c.execute(text("""INSERT INTO driver_wallet_transactions (car_code,driver_name,amount,transaction_type,source,comment,date)
            VALUES ('897','Synthetic previous',1234,'opening_balance','test','test',CURRENT_TIMESTAMP)"""))
    wallet=count(eng,"driver_wallet_transactions");tickets=count(eng,"auth_driver_tickets")
    resp=d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":token,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True})
    assert resp.status_code==409
    with eng.connect() as c:assert c.execute(text("SELECT SUM(amount) FROM driver_wallet_transactions WHERE car_code='897'")).scalar()==1234
    assert count(eng,"driver_wallet_transactions")==wallet and count(eng,"auth_driver_tickets")==tickets

def test_real_public_one_code_rejects_changed_tariff(fin_dash):
    _,_,d,eng,token=prepare_real_public_handover(fin_dash)
    with eng.begin() as c:c.execute(text("UPDATE cars SET weekly_payment=14000 WHERE code='897'"))
    wallet=count(eng,"driver_wallet_transactions");tickets=count(eng,"auth_driver_tickets")
    resp=d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":token,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True})
    assert resp.status_code==409
    assert count(eng,"driver_wallet_transactions")==wallet and count(eng,"auth_driver_tickets")==tickets

def test_real_photoact_is_disabled_without_verified_region(fin_dash):
    app=make_app(fin_dash.engine_url,**{**REAL,"LOCAL_SIGNING_REGION":"US","LOCAL_SIGNING_PREVIEW":True})
    d=app.test_client()
    assert d.get("/contract-local/signing-status",base_url=BASE).json["preview"]
    assert d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":"A"*32,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True}).status_code==503

OPERATIONAL=dict(LOCAL_SIGNING_REGION="US",LOCAL_SIGNING_READY=False,LOCAL_SIGNING_RULES_APPROVED=False,
                 LOCAL_SIGNING_SINGLE_WORKER=True,LOCAL_OPERATIONAL_READY=True,LOCAL_SIGNING_PREVIEW=True)

def test_operational_release_only_opaque_id_and_no_legal_attestation(fin_dash):
    eng=create_engine(fin_dash.engine_url)
    with eng.begin() as s:
        s.execute(text("UPDATE cars SET driver='', status='Свободна', daily_rent=1857, weekly_payment=13000, driver_deposit=0 WHERE code='897'"))
    app=make_app(fin_dash.engine_url,**OPERATIONAL);d=app.test_client();o=app.test_client();login(o)
    status=d.get("/contract-local/signing-status",base_url=BASE).json
    assert status["operational"] and not status["preview"] and status["rules"]=="fleetai-local-operational-code-v1"
    assert app.config["LOCAL_SIGNING_REGION"]=="US" and not app.config["LOCAL_SIGNING_RULES_APPROVED"]
    assert d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":"A"*32,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True}).status_code==409
    row=d.get("/contract-local/catalog",base_url=BASE).json["cars"][0]
    selection=d.post("/contract-local/select-car",base_url=BASE,headers=ORIGIN,json={"id":row["id"]}).json
    token=selection["invite"]
    data={"digest":"a"*64,"nonce":"2"*32,"originals_checked":True,"approved_document":True,"rules":status["rules"],"invite":token,"purpose":"contract",
          "assignment_name":"Synthetic personally identifiable name","assignment_approved":True}
    assert o.post("/contract-local/owner/issue",base_url=BASE,headers=csrf_headers(o),json=data).status_code==400
    assert o.post("/contract-local/owner/issue",base_url=BASE,headers=csrf_headers(o),json={**data,"assignment_name":"","passport":"1234"}).status_code==400
    issue_code=o.post("/contract-local/owner/issue",base_url=BASE,headers=csrf_headers(o),json={**data,"assignment_name":""})
    assert issue_code.status_code==200
    confirmation=confirm(d,token,"contract","2"*32,status["rules"],issue_code.json["code"])
    assert confirmation.json["receipt"]["kind"]=="operational-local-code-confirmation"
    assert o.post("/contract-local/owner/verify",base_url=BASE,headers=csrf_headers(o),json={"digest":"a"*64,"receipt":confirmation.json["receipt"]}).json["valid"]
    with eng.connect() as c:assert c.execute(text("SELECT driver FROM cars WHERE code='897'")).scalar()==""
    resp=d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":token,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True})
    assert resp.status_code==200
    assert resp.json["receipt"]["kind"]=="operational-driver-photo-check"
    with eng.connect() as c:
        name,status,daily,weekly=c.execute(text("SELECT driver,status,daily_rent,weekly_payment FROM cars WHERE code='897'")).one()
        assert __import__("re").fullmatch(r"Водитель-[0-9A-F]{12}",name) and status=="Работает" and (daily,weekly)==(1857,13000)
        assert c.execute(text("SELECT COUNT(*) FROM driver_wallet_transactions WHERE car_code='897' AND driver_name=:n AND comment LIKE 'V7_START:%'"),{"n":name}).scalar()==1
    assert d.post("/d/login",base_url=BASE,headers=ORIGIN,json={"ticket":resp.json["cabinet_url"].split("#token=")[1]}).status_code==200
    assert d.get("/api/d/me",base_url=BASE).json["car"]["code"]=="897"

def test_operational_release_requires_single_worker(fin_dash):
    app=make_app(fin_dash.engine_url,**{**OPERATIONAL,"LOCAL_SIGNING_SINGLE_WORKER":False})
    d=app.test_client()
    assert d.get("/contract-local/signing-status",base_url=BASE).json["preview"]
    assert d.post("/contract-local/real-photoact",base_url=BASE,headers=ORIGIN,json={"invite":"A"*32,"contract_nonce":"2"*32,"digest":"f"*64,"accepted_document":True}).status_code==503
