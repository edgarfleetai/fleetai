import hashlib
from test_dashboard_ai import make_app
from test_dashboard_v4 import BASE, csrf_headers, fin_dash, login

CFG=dict(LOCAL_SIGNING_READY=True,LOCAL_SIGNING_REGION="RU",
         LOCAL_SIGNING_RULES_APPROVED=True,LOCAL_SIGNING_SINGLE_WORKER=True)
RULE="fleetai-in-person-code-v1"
D=hashlib.sha256(b"synthetic contract").hexdigest()
N="1"*32
ORIGIN={"Origin":BASE}

def issue(owner,d=D,n=N,**more):
    return owner.post("/contract-local/owner/issue",base_url=BASE,headers=csrf_headers(owner),json={
        "digest":d,"nonce":n,"rules":RULE,"originals_checked":True,"approved_document":True,**more})

def confirm(driver,code,d=D,n=N,**more):
    return driver.post("/contract-local/sign",base_url=BASE,headers=ORIGIN,json={
        "digest":d,"nonce":n,"code":code,"rules":RULE,"accepted_document":True,**more})

def test_enabled_only_with_explicit_attestations(fin_dash):
    app=make_app(fin_dash.engine_url,LOCAL_SIGNING_READY=True)
    c=app.test_client()
    assert c.get("/contract-local/signing-status",base_url=BASE).json["ready"] is False
    assert confirm(c,"00000000").status_code==503

def test_local_signing_requires_owner_verification_and_binds_exact_contract(fin_dash):
    app=make_app(fin_dash.engine_url,**CFG);owner=app.test_client();driver=app.test_client();login(owner)
    assert driver.get("/contract-local/owner",base_url=BASE).status_code==401
    assert issue(owner,originals_checked=False).status_code==400
    assert issue(owner,passport="synthetic").status_code==400
    r=issue(owner);assert r.status_code==200,r.get_data(as_text=True)
    code=r.json["code"]
    assert issue(owner).status_code==409
    assert confirm(driver,code,d="f"*64).status_code==403
    assert confirm(driver,code,document="synthetic").status_code==400
    r=confirm(driver,code);assert r.status_code==200
    receipt=r.json["receipt"]
    assert receipt["digest"]==D and "code" not in receipt
    assert confirm(driver,code).status_code==409
    def verify(d,receipt):return owner.post("/contract-local/owner/verify",base_url=BASE,headers=csrf_headers(owner),json={"digest":d,"receipt":receipt}).json["valid"]
    assert verify(D,receipt)
    assert not verify("f"*64,receipt)
    assert not verify(D,{**receipt,"driver_confirmed_at":0})

def test_code_attempt_limit(fin_dash):
    app=make_app(fin_dash.engine_url,**CFG);owner=app.test_client();driver=app.test_client();login(owner)
    code=issue(owner).json["code"];wrong="00000000" if code!="00000000" else "00000001"
    for _ in range(5):assert confirm(driver,wrong).status_code==403
    assert confirm(driver,code).status_code==409

def test_preview_is_explicitly_not_legal_signing(fin_dash):
    app=make_app(fin_dash.engine_url,LOCAL_SIGNING_PREVIEW=True)
    owner=app.test_client();driver=app.test_client();login(owner)
    status=driver.get("/contract-local/signing-status",base_url=BASE).json
    assert status["ready"] and status["preview"] and status["rules"]=="fleetai-preview-code-v1"
    r=issue(owner,rules=status["rules"]);assert r.status_code==200
    r=confirm(driver,r.json["code"],rules=status["rules"])
    assert r.status_code==200 and r.json["receipt"]["kind"]=="test-only-not-signature"
