"""One owner-issued invitation from contract to the existing driver cabinet.

Only temporary token state and the car's existing assignment are kept. No
passport, contract text, photo, balance, rent or payment data is written.
Preview invitations only open the demonstration cabinet. Real invitations
require the already authorized signing configuration and an assigned driver.
"""
import hashlib
import hmac
import re
import secrets
import threading
import time
from flask import abort, jsonify, request
from fleetai import auth
from fleetai import db as fleet_db
from fleetai.models import Car
from .local_mode import modes

TOKEN=re.compile(r"^[A-Za-z0-9_-]{32}$")
TTL=7200
class Invitations:
    def __init__(self, app, link_url):
        self.legal,self.operational,self.real,self.preview=modes(app.config)
        self.link_url=link_url
        self.key=app.config["SECRET_KEY"].encode() if isinstance(app.config["SECRET_KEY"],str) else app.config["SECRET_KEY"]
        self.rows={}
        self.lock=threading.RLock()
    def _key(self, raw):
        if not isinstance(raw,str) or not TOKEN.fullmatch(raw):abort(400)
        return hashlib.sha256(raw.encode()).hexdigest()
    def _purge(self):
        now=time.time()
        for k,r in list(self.rows.items()):
            if r["expires"]<=now:self.rows.pop(k,None)
    def _catalog_id(self,code):
        return hmac.new(self.key,("catalog:"+code).encode(),hashlib.sha256).hexdigest()[:32]
    @staticmethod
    def _contract_vehicle_ready(car):
        from fleetai.routes import FLEET_CONTRACT_VEHICLES,FLEET_CONTRACT_OWNERS
        v=FLEET_CONTRACT_VEHICLES.get(car.code,{})
        owner=FLEET_CONTRACT_OWNERS.get(car.code)
        return bool(v.get("car_vin") and v.get("car_sts") and
                    (v.get("car_plate") or car.plate) and
                    (v.get("car_make") or car.brand) and (v.get("car_model") or car.model)
                    and owner and owner[1] and ("довер" not in owner[1].casefold() or owner[2]))
    def catalog(self):
        if self.preview:
            return [{"id":"demo-rio","model":"Kia Rio · 2020","daily":1857,"weekly":13000,"preview":True},
                    {"id":"demo-solaris","model":"Hyundai Solaris · 2019","daily":1800,"weekly":12600,"preview":True},
                    {"id":"demo-granta","model":"LADA Granta · 2023","daily":1500,"weekly":10500,"preview":True}]
        if not self.real:abort(503)
        from .data import RETIRED_CODES
        from fleetai.routes import effective_daily_rent
        with self.lock:
            self._purge();reserved={r["car"] for r in self.rows.values() if r.get("public") and not r["completed"]}
            with fleet_db.Session() as s:
                cars=s.query(Car).filter(Car.status=="Свободна").all()
                return [{"id":self._catalog_id(c.code),"model":" ".join(x for x in [c.brand,c.model,str(c.year or "")] if x),
                         "daily":int(effective_daily_rent(c) or 0),"weekly":int(c.weekly_payment or 0) or int(effective_daily_rent(c) or 0)*7,"preview":False}
                        for c in cars if not (c.driver or "").strip() and c.code not in RETIRED_CODES and c.code not in reserved
                        and int(effective_daily_rent(c) or 0)>0 and self._contract_vehicle_ready(c)]
    def select(self,item):
        if not isinstance(item,str) or len(item)>64:abort(400)
        if self.preview:
            data={
              "demo-rio":("DEMO-RIO","Kia Rio · 2020",1857,13000),
              "demo-solaris":("DEMO-SOLARIS","Hyundai Solaris · 2019",1800,12600),
              "demo-granta":("DEMO-GRANTA","LADA Granta · 2023",1500,10500)}
            if item not in data:abort(404)
            code,model,daily,weekly=data[item];raw=secrets.token_urlsafe(24)
            with self.lock:
                self._purge()
                if len(self.rows)>=256:abort(429)
                self.rows[self._key(raw)]={"owner":None,"car":code,"driver":"","epoch":0,"expires":time.time()+TTL,
                  "contract":None,"completed":False,"public":True}
            return {"invite":raw,"car":code,"model":model,"vin":"X0000000000000000","plate":"DEMO","sts":"DEMO",
                    "daily":daily,"weekly":weekly,"authority":"Учебная машина","preview":True}
        if not self.real:abort(503)
        from .data import RETIRED_CODES
        from fleetai.routes import FLEET_CONTRACT_VEHICLES,FLEET_CONTRACT_OWNERS,effective_daily_rent
        with self.lock:
            self._purge()
            if len(self.rows)>=256:abort(429)
            with fleet_db.Session() as s:
                car=next((c for c in s.query(Car).filter(Car.status=="Свободна").all()
                          if self._catalog_id(c.code)==item and c.code not in RETIRED_CODES and not (c.driver or "").strip()),None)
                if not car or not self._contract_vehicle_ready(car):abort(409)
                if any(r["car"]==car.code and r.get("public") and not r["completed"] for r in self.rows.values()):abort(409)
                daily=int(effective_daily_rent(car) or 0)
                if daily<=0:abort(409)
                v=FLEET_CONTRACT_VEHICLES.get(car.code,{})
                owner_info=FLEET_CONTRACT_OWNERS[car.code]
                # Only vehicle facts needed by this applicant's contract, not
                # investor/previous driver identity, account or ledger.
                result={"car":car.code,"model":" ".join(x for x in [v.get("car_make") or car.brand,v.get("car_model") or car.model,str(v.get("car_year") or car.year or "")] if x),
                        "vin":v.get("car_vin",""),"plate":v.get("car_plate") or car.plate or "","sts":v.get("car_sts",""),
                        "daily":daily,"weekly":int(car.weekly_payment or 0) or daily*7,"authority":owner_info[1],"preview":False}
                raw=secrets.token_urlsafe(24);result["invite"]=raw
                self.rows[self._key(raw)]={"owner":None,"car":car.code,"driver":"","epoch":auth._epoch(s,car.code),"expires":time.time()+1800,
                  "contract":None,"completed":False,"public":True,"daily":daily,"weekly":int(car.weekly_payment or 0),"stored_daily":int(car.daily_rent or 0),"vehicle_facts":{k:str(v.get(k) or "") for k in ("car_make","car_model","car_year","car_plate","car_vin","car_sts")},"authority":owner_info[1]}
                return result
    def create(self, owner, code):
        if not (self.real or self.preview):abort(503)
        if self.operational:return None
        if not isinstance(code,str) or not code or len(code)>32 or code!=code.strip():abort(400)
        with fleet_db.Session() as s:
            car=s.query(Car).filter(Car.code==code).first()
            if not car:abort(404)
            if self.real and not car.driver:return None
            epoch=auth._epoch(s,code)
            driver=car.driver or ""
        raw=secrets.token_urlsafe(24)
        with self.lock:
            self._purge()
            if len(self.rows)>=256:abort(429)
            self.rows[self._key(raw)]={"owner":owner,"car":code,"driver":driver,"epoch":epoch,"expires":time.time()+TTL,
                                       "contract":None,"completed":False}
        return raw
    def context(self, raw):
        with self.lock:
            self._purge();r=self.rows.get(self._key(raw))
            if not r or r["completed"]:abort(409)
            return {"car_code":r["car"],"contract_nonce":r["contract"],"preview":self.preview}
    def validate(self, raw, owner, purpose):
        if purpose not in ("contract","handover"):abort(400)
        if self.operational and purpose=="handover":abort(409)
        with self.lock:
            self._purge();r=self.rows.get(self._key(raw))
            if not r or r["completed"] or r["owner"] not in (None,owner):abort(409)
            if r["owner"] is None:r["owner"]=owner
            if purpose=="contract" and r["contract"] is not None:abort(409)
            if purpose=="handover" and r["contract"] is None:abort(409)
            if purpose=="handover" and self.real and r.get("public") and r.get("assignment_name"):abort(409)
            if purpose=="handover" and self.real and r.get("public") and not r["driver"]:
                # Existing assignment is made by owner under the current
                # dispatcher workflow before the handover signature. No
                # financial or assignment writes occur in the registration.
                with fleet_db.Session() as s:
                    current=auth.lock_driver_assignment(s,r["car"])
                    if not current or not current.driver:abort(409)
                    r["driver"]=current.driver;r["epoch"]=auth._epoch(s,r["car"])
            return r["car"]
    def needs_assignment(self, raw, owner):
        if not self.real:return False
        with self.lock:
            self._purge();r=self.rows.get(self._key(raw))
            if not r or r["owner"]!=owner:abort(409)
            return bool(r.get("public"))

    def plan_assignment(self, raw, owner, name, approved):
        """Owner authorizes a particular free-car assignment with the contract code."""
        if not self.real or self.preview or approved is not True:abort(403)
        if not isinstance(name,str) or len(name.strip())>100 or any(ord(c)<32 for c in name):abort(400)
        if self.operational and name.strip():abort(400,"В рабочем режиме используется только автоматически созданный служебный ID.")
        with self.lock:
            self._purge();r=self.rows.get(self._key(raw))
            if not r or r["owner"]!=owner or not r.get("public") or r["contract"] or r["completed"]:abort(409)
            return (name.strip() if not self.operational else "") or "Водитель-"+hmac.new(self.key,("alias:"+self._key(raw)).encode(),hashlib.sha256).hexdigest()[:12].upper()

    def complete_real_photoact(self, raw, contract_nonce, digest):
        """Real operation is available only under the existing legal/storage gates.
        Assignment, status transition, and ticket issuance commit together;
        previous balance and tariff must never be silently changed.
        """
        if not self.real or self.preview:abort(503)
        from sqlalchemy import func
        from fleetai.finance import moscow_now
        from fleetai.models import DriverWalletTransaction
        from fleetai.routes import _apply_driver_assignment_locked,effective_daily_rent
        from .vehicle_status import meta,change_locked
        with self.lock:
            self._purge();r=self.rows.get(self._key(raw))
            if not r or not r["owner"] or r["contract"]!=contract_nonce:abort(409)
            if r["completed"]:
                if r.get("photo_digest")!=digest or not r.get("cabinet_url"):abort(409)
                with fleet_db.Session() as s:
                    current=auth.lock_driver_assignment(s,r["car"])
                    if not current or current.driver!=r["driver"] or auth._epoch(s,r["car"])!=r["epoch"]:abort(409)
                return r["owner"],r["contract_confirmed_at"],r["photo_nonce"],r["photo_at"],r["cabinet_url"]
            planned=r.get("assignment_name")
            if planned:meta.create_all(fleet_db.engine,checkfirst=True)
            with fleet_db.Session() as s:
                current=auth.lock_driver_assignment(s,r["car"])
                if not current or auth._epoch(s,r["car"])!=r["epoch"]:abort(409)
                car=s.query(Car).filter(Car.code==r["car"]).one_or_none()
                if not car:abort(409)
                if r.get("public"):
                    if not planned or (current.driver or "").strip() or car.status!="Свободна":abort(409)
                    if self.operational and not re.fullmatch(r"Водитель-[0-9A-F]{12}",planned):abort(409)
                    from fleetai.routes import FLEET_CONTRACT_VEHICLES,FLEET_CONTRACT_OWNERS
                    v=FLEET_CONTRACT_VEHICLES.get(car.code,{})
                    if not self._contract_vehicle_ready(car) or {k:str(v.get(k) or "") for k in r["vehicle_facts"]}!=r["vehicle_facts"] or FLEET_CONTRACT_OWNERS[car.code][1]!=r["authority"]:abort(409)
                    if int(car.daily_rent or 0)!=r["stored_daily"] or int(car.weekly_payment or 0)!=r["weekly"] or int(effective_daily_rent(car) or 0)!=r["daily"]:abort(409)
                    balance=int(s.query(func.coalesce(func.sum(DriverWalletTransaction.amount),0)).filter(func.trim(DriverWalletTransaction.car_code)==r["car"].strip()).scalar() or 0)
                    if balance!=0 or int(car.driver_deposit or 0)!=0:abort(409)
                    day=moscow_now().date()
                    status,_=change_locked(s,{"car_code":r["car"],"status":"working","pause":False,"detach":False,"effective_date":day.isoformat(),"comment":"Выдача через подтверждённую регистрацию"},"REG:"+self._key(raw)[:48],r["owner"])
                    if status>=400:abort(409)
                    _apply_driver_assignment_locked(s,car,planned,r["daily"],0,day,preserve_tariff=True)
                    s.flush()
                elif self.operational or not r["driver"] or current.driver!=r["driver"]:abort(409)
                try:ticket,driver=auth.issue_driver_link(s,r["car"])
                except ValueError:abort(409)
                assigned_epoch=auth._epoch(s,r["car"])
                s.commit()
            r["driver"]=driver;r["epoch"]=assigned_epoch
            r["completed"]=True;r["photo_digest"]=digest;r["photo_nonce"]=secrets.token_hex(16);r["photo_at"]=int(time.time())
            r["cabinet_url"]=self.link_url(ticket)
            return r["owner"],r["contract_confirmed_at"],r["photo_nonce"],r["photo_at"],r["cabinet_url"]

    def complete_preview_photoact(self, raw, contract_nonce, digest):
        """Only the demo cabinet can be opened without a second owner code.
        Bind the photo checklist to the previous confirmed contract. A retry of
        the same digest is idempotent and can never issue a real driver ticket.
        """
        if not self.preview or self.real:abort(503)
        with self.lock:
            self._purge();r=self.rows.get(self._key(raw))
            if not r or not r["owner"] or r["contract"]!=contract_nonce:abort(409)
            if r["completed"]:
                if r.get("photo_digest")!=digest:abort(409)
            else:
                r["photo_digest"]=digest
                r["photo_nonce"]=secrets.token_hex(16)
                r["photo_at"]=int(time.time())
                r["completed"]=True
            return r["owner"],r["contract_confirmed_at"],r["photo_nonce"],r["photo_at"]

    def confirm(self, raw, owner, purpose, nonce, assignment_plan=None):
        with self.lock:
            self.validate(raw,owner,purpose);r=self.rows[self._key(raw)]
            if purpose=="contract":
                r["contract"]=nonce
                r["contract_confirmed_at"]=int(time.time())
                if assignment_plan is not None:r["assignment_name"]=assignment_plan
                return None
            if self.preview:
                r["completed"]=True
                return "/d/demo#cabinet"
            # Exact current assignment under the same lock used by existing
            # driver access issuance. No assignment or financial changes.
            with fleet_db.Session() as s:
                current=auth.lock_driver_assignment(s,r["car"])
                if not current or current.driver!=r["driver"] or auth._epoch(s,r["car"])!=r["epoch"]:
                    s.rollback();abort(409)
                try:ticket,_=auth.issue_driver_link(s,r["car"])
                except ValueError:s.rollback();abort(409)
                s.commit()
            r["completed"]=True
            return self.link_url(ticket)

def register(app, *, api_owner, write_guard, same_origin, link_url):
    invites=Invitations(app,link_url)
    @app.post("/contract-local/owner/invite")
    def local_invite():
        write_guard()
        if request.query_string or not request.is_json or (request.content_length or 0)>512:abort(400)
        b=request.get_json(silent=True)
        if not isinstance(b,dict) or set(b)!={"car_code"}:abort(400)
        if invites.operational:return jsonify(ok=False,message="Для новой выдачи используйте общую ссылку /contract-local."),409
        token=invites.create(api_owner(),b["car_code"])
        if not token:return jsonify(ok=False,message="Сначала назначьте водителя на выбранную машину обычным способом."),409
        return jsonify(ok=True,invite=token,preview=invites.preview,expires_in=TTL)
    @app.get("/contract-local/catalog")
    def local_catalog():
        if request.query_string:abort(400)
        return jsonify(ok=True,cars=invites.catalog(),preview=invites.preview)
    @app.post("/contract-local/select-car")
    def local_select():
        if request.query_string or not same_origin() or not request.is_json or (request.content_length or 0)>512:abort(400)
        b=request.get_json(silent=True)
        if not isinstance(b,dict) or set(b)!={"id"}:abort(400)
        return jsonify(ok=True,**invites.select(b["id"]))
    @app.post("/contract-local/invite-context")
    def local_invite_context():
        if request.query_string or not same_origin() or not request.is_json or (request.content_length or 0)>512:abort(400)
        b=request.get_json(silent=True)
        if not isinstance(b,dict) or set(b)!={"invite"}:abort(400)
        return jsonify(ok=True,**invites.context(b["invite"]))
    return invites
