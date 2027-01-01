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
 img=Image.new("RGB",(4000,3000),"#f3edc8");dr=ImageDraw.Draw(img);font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",136)
 for i,line in enumerate(["ОБРАЗЕЦ — НЕ ДОКУМЕНТ","ФАМИЛИЯ ТЕСТОВ","ИМЯ ТЕСТ","ОТЧЕСТВО ТЕСТОВИЧ"]): dr.text((250,400+i*360),line,font=font,fill="black")
 number=Image.new("RGB",(1800,220),"#f3edc8");ImageDraw.Draw(number).text((40,20),"12 34 567890",font=font,fill="black")
 img.paste(number.rotate(90,expand=True),(3600,650))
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
  page.locator("#scan-options summary").first.click()
  page.locator("#photo").set_input_files(str(photo));page.locator("#scan").click()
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
  print("PASS: synthetic Cyrillic OCR, mobile form, draft, no POST/external requests or web storage, clear")
  browser.close()
server.shutdown()
