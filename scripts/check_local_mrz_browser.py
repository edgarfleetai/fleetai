from pathlib import Path
import os, threading, tempfile
from flask import Flask
from werkzeug.serving import make_server
from PIL import Image,ImageDraw,ImageFont
from playwright.sync_api import sync_playwright
from dashboard.local_contract import register,CSP
app=Flask(__name__,static_folder=None)
register(app,Path.cwd()/"dashboard/static")
@app.after_request
def headers(r):
 r.headers["Content-Security-Policy"]=CSP;r.headers["Cache-Control"]="no-store";r.headers["Referrer-Policy"]="no-referrer";return r
server=make_server("127.0.0.1",0,app,threaded=True)
threading.Thread(target=server.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{server.server_port}"
with tempfile.TemporaryDirectory() as t:
 def digit(x):return str(sum((int(c) if c!="<" else 0)*[7,3,1][i%3] for i,c in enumerate(x))%10)
 main="123567890";birth="900101";extra="4270101160000<";f=main+digit(main);b=birth+digit(birth);e=extra+digit(extra);expiry="<<<<<<<"
 line1="PNRUSTESTOV<<TEST<TESTOVI3".ljust(44,"<");line2=f+"RUS"+b+"M"+expiry+e+digit(f+b+expiry+e)
 img=Image.new("RGB",(1760,520),"#f3edc8");dr=ImageDraw.Draw(img);font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",60)
 dr.text((60,180),line1,font=font,fill="black");dr.text((60,270),line2,font=font,fill="black")
 photo=Path(t)/"fake.png";img.save(photo)
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"),args=["--no-sandbox"])
  page=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
  requests=[];errors=[]
  page.on("request",lambda r:requests.append((r.method,r.url)))
  page.on("pageerror",lambda e: errors.append(str(e)))
  page.goto(url+"/contract-local#car=DEMO&model=TEST%202026&vin=X0000000000000000&plate=TEST&sts=TEST&daily=1800&weekly=12600")
  assert page.locator("#car").input_value()=="DEMO"
  assert page.locator("#weekly").input_value()=="12600"
  assert "#" not in page.url
  # New identity after demo autofill must never inherit stale passport numbers.
  page.locator("#sample").click()
  page.locator("#series").fill("9999");page.locator("#number").fill("999999")
  page.locator("#scan-options summary").first.click()
  page.locator("#paste-options summary").click()
  page.locator("#mrz-text").fill(line1+"\n"+"9"+line2[1:])
  page.locator("#mrz-paste").click()
  assert page.locator("#series").input_value()=="" and page.locator("#number").input_value()==""
  page.locator("#mrz-text").fill(line1+"\n"+line2)
  page.locator("#mrz-paste").click()
  assert page.locator("#series").input_value()=="1234" and page.locator("#number").input_value()=="567890"
  page.locator("#ocr-mode").select_option("mrz");page.locator("#photo").set_input_files(str(photo));page.locator("#scan").click()
  page.locator("#status").get_by_text(__import__("re").compile("Проверьте|Распознавание не удалось")).wait_for(timeout=120000)
  assert page.locator("#status").inner_text().startswith("Проверьте"), (page.locator("#status").inner_text(),errors)
  assert page.locator("#name").input_value()=="ТЕСТОВ ТЕСТ ТЕСТОВИЧ",page.locator("#name").input_value()
  assert page.locator("#series").input_value()=="1234"
  assert page.locator("#number").input_value()=="567890"
  for ident,value in {"car":"DEMO","model":"TEST 2026","vin":"X0000000000000000","plate":"TEST","sts":"TEST","daily":"1800","weekly":"12600"}.items():page.locator("#"+ident).fill(value)
  page.locator("#prepare").click()
  assert "ТЕСТОВ ТЕСТ ТЕСТОВИЧ" in page.locator("#output").inner_text()
  assert "5 000 ₽" in page.locator("#output").inner_text()
  assert page.locator("#print").is_enabled()
  assert all(m=="GET" and (u.startswith(url+"/contract-local") or u.startswith("blob:"+url+"/")) for m,u in requests),requests
  assert page.evaluate("localStorage.length===0 && sessionStorage.length===0")
  page.locator("#edit-data").click();page.locator("#clear").click()
  assert page.locator("#name").input_value()=="" and page.locator("#output").inner_text()==""
  print("PASS: synthetic Russian MRZ two-line OCR, check digits, draft, no POST/external requests or persistence")
  browser.close()
server.shutdown()
