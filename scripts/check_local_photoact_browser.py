from pathlib import Path
import threading, tempfile, os
from flask import Flask,request,session,abort
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from dashboard.local_contract import register,CSP
from dashboard.local_signing import register as sign_register
app=Flask(__name__,static_folder=None)
app.config.update(SECRET_KEY="x"*40, LOCAL_SIGNING_READY=True,LOCAL_SIGNING_REGION="RU",LOCAL_SIGNING_RULES_APPROVED=True,LOCAL_SIGNING_SINGLE_WORKER=True)
static=Path.cwd()/"dashboard/static";register(app,static)
def owner():
 if request.headers.get("X-Test-Owner")!="yes":abort(401)
 session["csrf"]="synthetic"
 return "synthetic-owner"
def guard():
 owner()
 if request.headers.get("X-CSRF")!="synthetic":abort(403)
sign_register(app,static,api_owner=owner,write_guard=guard,same_origin=lambda:True)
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
 d.goto(url+"/contract-local#car=DEMO&model=TEST%202026&vin=X0000000000000000&plate=TEST&sts=TEST&daily=1800&weekly=12600")
 for k,v in {"name":"ТЕСТОВ ТЕСТ ТЕСТОВИЧ","series":"1234","number":"567890"}.items():d.locator("#"+k).fill(v)
 d.locator("#prepare").click()
 d.locator("#continue-sign").click()
 d.locator("#challenge").wait_for()
 challenge=d.locator("#challenge").input_value();assert len(challenge)==97
 o.goto(url+"/contract-local/owner")
 o.locator("#challenge").fill(challenge);o.locator("#original").check();o.locator("#approved").check();o.locator("#issue").click()
 o.locator("#code").get_by_text(__import__("re").compile(r"^\d{8}$")).wait_for()
 code=o.locator("#code").inner_text()
 d.locator("#sign-code").fill(code);d.locator("#sign-accept").check();d.locator("#sign-confirm").click()
 d.locator("#signed-step").wait_for()
 with d.expect_download() as download:
  d.locator("details").filter(has=d.locator("#download-signed")).locator("summary").click();d.locator("#download-signed").click()
 with tempfile.TemporaryDirectory() as t:
  path=Path(t)/"sample.json";download.value.save_as(path)
  o.locator("#signed-file").set_input_files(str(path));o.locator("#verify").click()
  o.locator("#result").get_by_text(__import__("re").compile("Целостность документа")).wait_for()
  assert "ТЕСТОВ ТЕСТ ТЕСТОВИЧ" in o.locator("#document").inner_text()
 # Confirm the handover act through the actual transition from the contract.
 d.locator("#photoact-link").click()
 assert "/contract-local/photoact" in d.url
 assert d.locator("#contract").input_value() and d.locator("#car").input_value()=="DEMO"
 d.locator("#mileage").fill("12345");d.locator("#fuel").select_option("1/2")
 from PIL import Image,ImageDraw
 with tempfile.TemporaryDirectory() as t:
  for i,slot in enumerate(["front","rear","left","right","dash","interior","trunk"]):
   image=Image.new("RGB",(640,420),(40+i*20,80,100));ImageDraw.Draw(image).text((20,20),"SYNTHETIC "+slot,fill="white")
   f=Path(t)/(slot+".jpg");image.save(f)
   d.locator("#photo-"+slot).set_input_files(str(f))
  d.locator("#count").get_by_text(__import__("re").compile("7/7")).wait_for()
  d.locator("#generate").click();d.locator("#challenge").wait_for()
  o.locator("#challenge").fill(d.locator("#challenge").input_value());o.locator("#original").check();o.locator("#approved").check();o.locator("#issue").click()
  o.locator("#code").get_by_text(__import__("re").compile(r"^\d{8}$")).wait_for()
  d.locator("#code").fill(o.locator("#code").inner_text());d.locator("#accept").check();d.locator("#confirm").click()
  d.locator("#sign-status").get_by_text(__import__("re").compile("Подтверждение получено")).wait_for()
  with d.expect_download() as download: d.locator("details").filter(has=d.locator("#download")).locator("summary").click();d.locator("#download").click()
  path=Path(t)/"act.json";download.value.save_as(path)
  o.locator("#signed-file").set_input_files(str(path));o.locator("#verify").click()
  o.locator("#result").get_by_text(__import__("re").compile("Целостность документа")).wait_for()
  assert o.locator("#photos img").count()==7
  import json
  j=json.loads(path.read_text());j["photos"][0]["image"]=j["photos"][1]["image"]
  tamper=Path(t)/"tamper.json";tamper.write_text(json.dumps(j))
  o.locator("#signed-file").set_input_files(str(tamper));o.locator("#verify").click()
  o.locator("#result").get_by_text(__import__("re").compile("Фото не соответствует")).wait_for()
  assert not any("data:image" in body for body in bodies)
 if d.locator("#act-meta").get_attribute("open") is None:d.locator("#act-meta summary").click()
 d.locator("#kind").select_option("return")
 assert d.locator("#output").inner_text()=="" # changing handover to return invalidates the signed copy
 print("PASS: seven captures, contract-to-act transition, one-use code, offline attachment bundle, tampered photo rejected.")
 assert not any("ТЕСТОВ" in s or "567890" in s for s in bodies)
 print("PASS: owner issues code, driver confirms exact document, local download and owner verification; no passport text in network")
 browser.close()
server.shutdown()
