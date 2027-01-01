from pathlib import Path
import threading, tempfile, os, subprocess
from flask import Flask,request,session,abort,jsonify
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from dashboard.local_contract import register,CSP
from dashboard.local_signing import register as sign_register
app=Flask(__name__,static_folder=None)
app.config.update(SECRET_KEY="x"*40, LOCAL_SIGNING_PREVIEW=True)
static=Path.cwd()/"dashboard/static";register(app,static)
def owner():
 if request.headers.get("X-Test-Owner")!="yes":abort(401)
 session["csrf"]="synthetic"
 return "synthetic-owner"
def guard():
 owner()
 if request.headers.get("X-CSRF")!="synthetic":abort(403)
class PreviewInvite:
 def __init__(self):self.contract=None;self.completed=False
 def validate(self,raw,owner,purpose):
  assert raw=="A"*32 and owner=="synthetic-owner"
  if self.completed or (purpose=="contract")!=(self.contract is None):abort(409)
  return "DEMO"
 def confirm(self,raw,owner,purpose,nonce):
  self.validate(raw,owner,purpose)
  if purpose=="contract":self.contract=nonce;return None
  self.completed=True;return "/d/demo#cabinet"
 def complete_preview_photoact(self,raw,contract_nonce,digest):
  assert raw=="A"*32 and self.contract==contract_nonce and not self.completed
  self.completed=True;return "synthetic-owner",1234567890,"c"*32,1234567891
inv=PreviewInvite()
@app.get("/contract-local/catalog")
def catalog():
 return jsonify(ok=True,preview=True,cars=[{"id":"demo-rio","model":"TEST 2026","daily":1800,"weekly":12600,"preview":True}])
@app.post("/contract-local/select-car")
def select():
 assert request.json["id"]=="demo-rio"
 return jsonify(ok=True,invite="A"*32,car="DEMO",model="TEST 2026",vin="X0000000000000000",plate="TEST",sts="TEST",daily=1800,weekly=12600,authority="Учебный",preview=True)
@app.post("/contract-local/invite-context")
def ctx():
 assert request.json["invite"]=="A"*32
 return jsonify(ok=True,car_code="DEMO",contract_nonce=inv.contract,preview=True)
sign_register(app,static,api_owner=owner,write_guard=guard,same_origin=lambda:True,invites=inv)
@app.after_request
def headers(r):
 r.headers["Content-Security-Policy"]=CSP;r.headers["Cache-Control"]="no-store";return r
server=make_server("127.0.0.1",0,app,threaded=True);threading.Thread(target=server.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{server.server_port}"
with sync_playwright() as pw:
 browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/tmp/chromium"),args=["--no-sandbox"])
 d=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,accept_downloads=True)
 o=browser.new_page(extra_http_headers={"X-Test-Owner":"yes"})
 bodies=[]
 d.on("request",lambda r:bodies.append(r.post_data or ""))
 d.goto(url+"/contract-local")
 assert d.locator("#registration-start").is_visible() and not d.locator("#choose-car").is_visible()
 d.locator("#prephone").press_sequentially("9000000000")
 assert d.locator("#prephone").input_value()=="+7 (900) 000-00-00"
 d.locator("#prephone").fill("89000000000");assert d.locator("#prephone").input_value()=="+7 (900) 000-00-00"
 d.locator("#prephone").fill("+998900000000");assert d.locator("#prephone").input_value()=="+998900000000"
 d.locator("#prephone").fill("9000000000")
 d.locator("#begin-registration").click()
 d.locator("#catalog-list button").click()
 d.locator("#identity-step").wait_for()
 assert d.locator("#identity-step").is_visible() and not d.locator("#choose-car").is_visible()
 assert not d.locator("#scan-options").get_attribute("open") == "" and not d.locator("#vehicle-conditions").get_attribute("open") == ""
 for k,v in {"name":"ТЕСТОВ ТЕСТ ТЕСТОВИЧ","series":"1234","number":"567890"}.items():d.locator("#"+k).fill(v)
 assert d.locator("#car").input_value()=="DEMO"
 assert d.locator("#daily").input_value()=="1800"
 d.locator("#prepare").click()
 assert d.locator("#review-step").is_visible() and not d.locator("#identity-step").is_visible() and not d.locator("#signing").is_visible()
 contract=d.locator("#output").inner_text()
 today=d.evaluate("new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())")
 number=__import__("re").search(r"КП-\d{8}-[A-F0-9]{10}",contract)[0]
 assert number.startswith("КП-"+today.replace("-","")) and ".".join(today.split("-")[::-1]) in contract
 assert contract.count(number)==3 and "№ ______" not in contract
 assert "+7 (900) 000-00-00" in contract
 d.locator("#edit-data").click();assert d.locator("#name").input_value()=="ТЕСТОВ ТЕСТ ТЕСТОВИЧ"
 d.locator("#prepare").click();assert number in d.locator("#output").inner_text();d.locator("#continue-sign").click()
 assert d.locator("#signing").is_visible() and not d.locator("#review-step").is_visible()
 d.locator("#challenge").wait_for()
 challenge=d.locator("#challenge").input_value();assert challenge.endswith("."+"A"*32+".contract")
 o.goto(url+"/contract-local/owner")
 o.locator("#challenge").fill(challenge);o.locator("#original").check();o.locator("#approved").check();o.locator("#issue").click()
 o.locator("#code").get_by_text(__import__("re").compile(r"^\d{8}$")).wait_for()
 code=o.locator("#code").inner_text()
 d.locator("#sign-code").fill(code);d.locator("#sign-accept").check();d.locator("#sign-confirm").click()
 d.locator("#signed-status").get_by_text(__import__("re").compile("Учебный код подтверждён")).wait_for()
 assert not d.locator("#signing").is_visible() and d.locator("#signed-step").is_visible()
 with d.expect_download() as pdf_download:
  d.locator("#download-pdf").click()
 with tempfile.TemporaryDirectory() as t:
  pdf=Path(t)/"contract.pdf";pdf_download.value.save_as(pdf)
  assert pdf_download.value.suggested_filename.endswith(".pdf")
  assert pdf.read_bytes().startswith(b"%PDF-1.4")
  info=subprocess.check_output(["pdfinfo",str(pdf)],text=True)
  assert "A4" in info and int(__import__("re").search(r"Pages:\s+(\d+)",info)[1])>=2
 # Simulate the native iPhone share interface: direct file, cancel, and retry
 # must preserve the current registration screen and contract unchanged.
 d.evaluate("""() => {
  Object.defineProperty(navigator,'canShare',{configurable:true,value:({files})=>files.length===1 && files[0].type==='application/pdf'});
  Object.defineProperty(navigator,'share',{configurable:true,value:async({files})=>{
   window.sharedFile=files[0].name;
   if(!window.shareRetried){window.shareRetried=true;throw new DOMException('cancelled','AbortError');}
  }});
 }""")
 original_url=d.url
 d.locator("#download-pdf").click();d.locator("#pdf-status").get_by_text(__import__("re").compile("Сохранение отменено")).wait_for()
 assert d.url==original_url and d.locator("#signed-step").is_visible()
 d.locator("#download-pdf").click();d.locator("#pdf-status").get_by_text(__import__("re").compile("Можно продолжить")).wait_for()
 assert d.url==original_url and d.locator("#photoact-link").is_visible()
 assert d.evaluate("window.sharedFile").endswith(".pdf")
 d.evaluate("delete navigator.share;delete navigator.canShare")
 with d.expect_download() as download:
  d.locator("details").filter(has=d.locator("#download-signed")).locator("summary").click();d.locator("#download-signed").click()
 with tempfile.TemporaryDirectory() as t:
  path=Path(t)/"sample.json";download.value.save_as(path)
  o.locator("#signed-file").set_input_files(str(path));o.locator("#verify").click()
  o.locator("#result").get_by_text(__import__("re").compile("Учебная квитанция")).wait_for()
  assert "ТЕСТОВ ТЕСТ ТЕСТОВИЧ" in o.locator("#document").inner_text()
 # Confirm the handover act through the actual transition from the contract.
 d.locator("#photoact-link").click()
 assert "/contract-local/photoact" in d.url
 assert d.locator("#contract").input_value() and d.locator("#car").input_value()=="DEMO"
 d.locator("#mileage").fill("12345")
 from PIL import Image,ImageDraw
 with tempfile.TemporaryDirectory() as t:
  for i,slot in enumerate(["front","rear","left","right","dash","interior","trunk"]):
   image=Image.new("RGB",(640,420),(40+i*20,80,100));ImageDraw.Draw(image).text((20,20),"SYNTHETIC "+slot,fill="white")
   f=Path(t)/(slot+".jpg");image.save(f)
   d.locator("#photo-"+slot).set_input_files(str(f))
  d.locator("#count").get_by_text(__import__("re").compile("7/7")).wait_for()
  d.locator("#generate").click()
  assert d.locator("#fuel").get_attribute("aria-invalid")=="true"
  assert d.locator("#field-error").inner_text()=="Выберите уровень топлива."
  assert d.locator("#count").inner_text()=="7/7"
  d.locator("#fuel").select_option("1/2")
  assert d.locator("#fuel").get_attribute("aria-invalid") is None
  d.locator("#generate").click()
  d.locator("#completed-status").wait_for()
  assert not d.locator("#signing").is_visible()
  assert d.locator("#demo-cabinet").is_visible()
  assert d.locator("#generate").is_disabled()
  assert "Фотоконтроль завершён" in d.locator("#completed-status").inner_text()
  assert number in d.locator("#output").inner_text()
  with d.expect_download() as pdf_download:
   d.locator("#download-pdf").click()
  pdf=Path(t)/"photoact.pdf";pdf_download.value.save_as(pdf)
  assert pdf_download.value.suggested_filename.endswith(".pdf")
  info=subprocess.check_output(["pdfinfo",str(pdf)],text=True)
  assert "A4" in info and int(__import__("re").search(r"Pages:\s+(\d+)",info)[1])>=5
  with d.expect_download() as download: d.locator("details").filter(has=d.locator("#download")).locator("summary").click();d.locator("#download").click()
  path=Path(t)/"act.json";download.value.save_as(path)
  o.locator("#signed-file").set_input_files(str(path));o.locator("#verify").click()
  o.locator("#result").get_by_text(__import__("re").compile("Учебная квитанция")).wait_for()
  assert o.locator("#photos img").count()==7
  assert d.locator("#demo-cabinet").get_attribute("href").endswith("/d/demo#cabinet")
  import json
  j=json.loads(path.read_text());j["photos"][0]["image"]=j["photos"][1]["image"]
  tamper=Path(t)/"tamper.json";tamper.write_text(json.dumps(j))
  o.locator("#signed-file").set_input_files(str(tamper));o.locator("#verify").click()
  o.locator("#result").get_by_text(__import__("re").compile("Фото не соответствует")).wait_for()
  assert not any("data:image" in body for body in bodies)
  assert sum(1 for body in bodies if '"code":' in body)==1
 assert d.locator("#kind").is_disabled() # confirmed preview cannot change its photo evidence
 print("PASS: one contract code, driver-only photo checklist confirmation, direct cabinet and tamper rejection.")
 assert not any("ТЕСТОВ" in s or "567890" in s for s in bodies)
 print("PASS: owner issues code, driver confirms exact document, local download and owner verification; no passport text in network")
 browser.close()
server.shutdown()
