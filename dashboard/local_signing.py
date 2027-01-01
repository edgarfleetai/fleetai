"""One-time in-person signing evidence. Raw documents never cross this boundary.

Deliberately not enabled for real signing until the operator's legal rules and
data-processing arrangements are verified. No lease, assignment, or wallet writes.
The current implementation uses one process for short-lived challenge state.
"""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from flask import abort, jsonify, request, send_file, session
from werkzeug.exceptions import HTTPException
from .local_mode import modes

HEX64=re.compile(r"^[0-9a-f]{64}$")
KEY=re.compile(r"^[0-9a-f]{32}$")
CODE=re.compile(r"^[0-9]{8}$")
TTL=600
ATTEMPTS=5
MAX_PENDING=256
RULESET="fleetai-in-person-code-v1"

def register(app, static_dir, *, api_owner, write_guard, same_origin, invites=None):
    pending={}
    lock=threading.Lock()
    legal,operational,real,preview=modes(app.config)
    enabled=real or preview
    active_rules=RULESET if legal else "fleetai-local-operational-code-v1" if operational else "fleetai-preview-code-v1"
    evidence_kind="in-person-code-evidence" if legal else "operational-local-code-confirmation" if operational else "test-only-not-signature"
    # Domain separate from session tokens. Stable secret is needed for verifying exported proof.
    secret=app.config["SECRET_KEY"]
    if isinstance(secret,str):
        secret=secret.encode()
    key=hmac.digest(secret,("fleetai:local-signing:receipt:v1:"+active_rules).encode(),"sha256")
    def mac(data):
        return hmac.new(key,json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode(),"sha256").hexdigest()
    def body(fields, optional=()):
        if request.query_string or not same_origin():
            abort(403)
        if not request.is_json or (request.content_length or 0)>4096:
            abort(400)
        b=request.get_json(silent=True)
        if not isinstance(b,dict) or set(b) not in (set(fields),set(fields)|{"invite","purpose"},set(fields)|{"invite","purpose"}|set(optional)):
            abort(400)
        return b
    def challenge(b):
        d,n=b["digest"],b["nonce"]
        if not isinstance(d,str) or not HEX64.fullmatch(d) or not isinstance(n,str) or not KEY.fullmatch(n):
            abort(400)
        return d,n
    def ready():
        if not enabled: abort(503)
    def clean(now):
        for n,r in list(pending.items()):
            if r["expires"]<=now: pending.pop(n,None)
    @app.get("/contract-local/signing-status")
    def local_sign_status():
        if request.query_string: abort(400)
        return jsonify(ready=enabled, rules=active_rules, preview=preview, operational=operational)
    @app.get("/contract-local/owner")
    def local_sign_owner():
        api_owner()
        return send_file(static_dir/"local-sign-owner.html",mimetype="text/html",max_age=0)
    @app.get("/contract-local/owner/session")
    def local_sign_session():
        api_owner()
        if request.query_string: abort(400)
        return jsonify(ready=enabled,csrf=session.get("csrf",""),rules=active_rules,preview=preview,operational=operational)
    @app.post("/contract-local/owner/issue")
    def local_sign_issue():
        ready();write_guard()
        owner=api_owner()
        b=body(("digest","nonce","originals_checked","approved_document","rules"),("assignment_name","assignment_approved"))
        d,n=challenge(b)
        if operational and (not b.get("invite") or b.get("purpose")!="contract"):abort(400)
        car_code=None
        if "invite" in b:
            if invites is None:abort(400)
            car_code=invites.validate(b["invite"],owner,b["purpose"])
        if b["originals_checked"] is not True or b["approved_document"] is not True or b["rules"]!=active_rules:
            abort(400)
        plan=None
        if "assignment_name" in b:
            if invites is None or b.get("purpose")!="contract":abort(400)
            plan=invites.plan_assignment(b["invite"],owner,b["assignment_name"],b["assignment_approved"])
        if real and b.get("purpose")=="contract" and invites.needs_assignment(b["invite"],owner) and plan is None:
            return jsonify(ok=False,message="Для свободной машины подтвердите назначение после фотоконтроля."),400
        now=int(time.time())
        with lock:
            clean(now)
            if n in pending: abort(409)
            if len(pending)>=MAX_PENDING: abort(429)
            code=f"{secrets.randbelow(100_000_000):08d}"
            pending[n]={"digest":d,"code_mac":mac([n,d,code]),"issued":now,"expires":now+TTL,
                        "owner":mac(["owner",owner]),"owner_identifier":owner,"attempts":0,"consumed":False,
                        "invite":b.get("invite"),"purpose":b.get("purpose"),"assignment_plan":plan}
        return jsonify(code=code,expires=now+TTL,car_code=car_code)
    @app.post("/contract-local/sign")
    def local_sign_confirm():
        ready()
        b=body(("digest","nonce","code","accepted_document","rules"))
        d,n=challenge(b)
        if operational and (not b.get("invite") or b.get("purpose")!="contract"):abort(400)
        if not isinstance(b["code"],str) or not CODE.fullmatch(b["code"]) or b["accepted_document"] is not True or b["rules"]!=active_rules:
            abort(400)
        now=int(time.time())
        with lock:
            clean(now)
            r=pending.get(n)
            if not r or r["consumed"] or r["attempts"]>=ATTEMPTS:
                abort(409)
            r["attempts"]+=1
            if (r["invite"]!=b.get("invite") or r["purpose"]!=b.get("purpose")
                or not hmac.compare_digest(r["digest"],d) or not hmac.compare_digest(r["code_mac"],mac([n,d,b["code"]]))):
                abort(403)
            cabinet_url=None
            if r["invite"] is not None:
                if invites is None:abort(400)
                cabinet_url=invites.confirm(r["invite"],r["owner_identifier"],r["purpose"],n,assignment_plan=r["assignment_plan"]) if r["assignment_plan"] is not None else invites.confirm(r["invite"],r["owner_identifier"],r["purpose"],n)
            r["consumed"]=True
            r["code_mac"]=""
            receipt={"v":1,"digest":d,"nonce":n,"owner_ref":r["owner"],"owner_confirmed_at":r["issued"],
                     "driver_confirmed_at":now,"rules":active_rules,"kind":evidence_kind}
            receipt["proof"]=mac(receipt)
        return jsonify(receipt=receipt,cabinet_url=cabinet_url)
    @app.post("/contract-local/preview-photoact")
    def local_preview_photoact():
        # This is explicit driver checklist confirmation, not a second legal
        # signature or proof that the owner reviewed the car photos.
        if not preview or real or invites is None:abort(503)
        b=body(("digest","invite","contract_nonce","accepted_document"))
        if set(b)!={"digest","invite","contract_nonce","accepted_document"}:abort(400)
        d=b["digest"];n=b["contract_nonce"]
        if not isinstance(d,str) or not HEX64.fullmatch(d) or not isinstance(n,str) or not KEY.fullmatch(n) or b["accepted_document"] is not True:abort(400)
        owner,contract_at,nonce,at=invites.complete_preview_photoact(b["invite"],n,d)
        receipt={"v":1,"digest":d,"nonce":nonce,"owner_ref":mac(["owner",owner]),"owner_confirmed_at":contract_at,
                 "driver_confirmed_at":at,"rules":active_rules,"kind":"test-only-photo-check"}
        receipt["proof"]=mac(receipt)
        return jsonify(receipt=receipt,cabinet_url="/d/demo#cabinet")

    @app.post("/contract-local/real-photoact")
    def local_real_photoact():
        # A driver photo checklist is not a second signature. The original owner
        # code authorizes a specific assignment only under the existing gates.
        if not real or preview or invites is None:abort(503)
        b=body(("digest","invite","contract_nonce","accepted_document"))
        if set(b)!={"digest","invite","contract_nonce","accepted_document"}:abort(400)
        d=b["digest"];n=b["contract_nonce"]
        if not isinstance(d,str) or not HEX64.fullmatch(d) or not isinstance(n,str) or not KEY.fullmatch(n) or b["accepted_document"] is not True:abort(400)
        try:owner,contract_at,nonce,at,cabinet=invites.complete_real_photoact(b["invite"],n,d)
        except HTTPException as error:
            if error.code==409:return jsonify(ok=False,message="Выдача приостановлена: владелец должен проверить доступность машины, тариф и предыдущий расчёт."),409
            raise
        receipt={"v":1,"digest":d,"nonce":nonce,"owner_ref":mac(["owner",owner]),"owner_confirmed_at":contract_at,
                 "driver_confirmed_at":at,"rules":active_rules,"kind":"operational-driver-photo-check" if operational else "driver-photo-check-evidence"}
        receipt["proof"]=mac(receipt)
        return jsonify(receipt=receipt,cabinet_url=cabinet)

    @app.post("/contract-local/owner/verify")
    def local_sign_verify():
        ready();write_guard()
        owner=api_owner()
        b=body(("digest","receipt"))
        if set(b)!={"digest","receipt"}:abort(400)
        if not isinstance(b["digest"],str) or not HEX64.fullmatch(b["digest"]): abort(400)
        r=b["receipt"]
        fields={"v","digest","nonce","owner_ref","owner_confirmed_at","driver_confirmed_at","rules","kind","proof"}
        if not isinstance(r,dict) or set(r)!=fields or not isinstance(r["proof"],str): abort(400)
        expected=mac({k:v for k,v in r.items() if k!="proof"})
        ok=(hmac.compare_digest(expected,r["proof"]) and r["digest"]==b["digest"]
            and r["owner_ref"]==mac(["owner",owner]) and r["rules"]==active_rules and (r["kind"]==evidence_kind or (preview and r["kind"]=="test-only-photo-check") or (legal and r["kind"]=="driver-photo-check-evidence") or (operational and r["kind"]=="operational-driver-photo-check")))
        return jsonify(valid=ok)
