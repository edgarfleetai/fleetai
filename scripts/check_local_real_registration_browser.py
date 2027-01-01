"""Full real-mode workflow on an isolated local SQLite database. No real data or payments."""
from pathlib import Path
import tempfile, os, threading, socket
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from PIL import Image,ImageDraw
from fleetai.models import Base
import fleetai.auth_models # register authentication tables
from dashboard.app import create_app
from fleetai import routes

operational=os.environ.get("CHECK_OPERATIONAL_ID_ONLY")=="1"
with tempfile.TemporaryDirectory() as root:
    tmp=Path(root); db_url="sqlite:///"+str(tmp/"synthetic.sqlite")
    engine=create_engine(db_url); Base.metadata.create_all(engine)
    with engine.begin() as s:
        s.execute(text("INSERT INTO auth_owners (id,username,password_hash) VALUES (1,'owner',:hash)"),
                  {"hash":generate_password_hash("synthetic-browser-password",method="pbkdf2:sha256:1000")})
        s.execute(text("INSERT INTO cars (id,code,brand,model,plate,status,driver,owner_type,daily_rent,weekly_payment,driver_deposit) VALUES (1,'897','Kia','Rio','TEST','Свободна','','own',1857,13000,0)"))
    routes.FLEET_CONTRACT_VEHICLES={"897":{"car_make":"Kia","car_model":"Rio","car_plate":"TEST","car_vin":"X0000000000000000","car_year":"2020","car_sts":"TEST"}}
    routes.FLEET_CONTRACT_OWNERS={"897":("Synthetic owner","Собственность","")}
    sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
    origin=f"https://127.0.0.1:{port}"
    app=create_app({"TESTING":True,"SECRET_KEY":"x"*40,"DATABASE_URL":db_url,"PUBLIC_URL":origin,
                    "LOCAL_SIGNING_READY":not operational,"LOCAL_SIGNING_REGION":"US" if operational else "RU","LOCAL_SIGNING_RULES_APPROVED":not operational,"LOCAL_SIGNING_SINGLE_WORKER":True,"LOCAL_OPERATIONAL_READY":operational,
                    "WIALON_FETCH":lambda:([],None),"TBANK_READY":True})
    server=make_server("127.0.0.1",port,app,threaded=True,ssl_context="adhoc");threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/tmp/chromium"),args=["--no-sandbox"])
            owner=browser.new_page(ignore_https_errors=True);driver=browser.new_page(ignore_https_errors=True,viewport={"width":390,"height":844},is_mobile=True,has_touch=True,accept_downloads=True)
            bodies=[];driver.on("request",lambda r:bodies.append(r.post_data or ""))
            owner.goto(origin+"/login");owner.locator('input[name="username"]').fill("owner");owner.locator('input[name="password"]').fill("synthetic-browser-password")
            owner.get_by_role("button",name="Войти").click();owner.wait_for_url(origin+"/")
            driver.goto(origin+"/contract-local");driver.locator("#begin-registration").click();driver.locator("#catalog-list button").click();driver.locator("#identity-step").wait_for()
            for key,val in {"name":"ТЕСТОВ ТЕСТ ТЕСТОВИЧ","series":"1234","number":"567890"}.items():driver.locator("#"+key).fill(val)
            assert driver.locator("#vin").input_value()=="X0000000000000000"
            assert driver.locator("#vin").get_attribute("readonly") is not None
            driver.locator("#prepare").click();driver.locator("#continue-sign").click()
            owner.goto(origin+"/contract-local/owner");owner.locator("#challenge").fill(driver.locator("#challenge").input_value())
            owner.locator("#original").check();owner.locator("#approved").check()
            if operational:owner.locator("#assignment-name").wait_for(state="hidden");assert owner.locator("#assignment-name").is_disabled()
            else:owner.locator("#assignment-name").fill("Служебный тест 897")
            owner.locator("#assignment-approve").check()
            owner.locator("#issue").click();owner.locator("#code").get_by_text(__import__("re").compile(r"^\d{8}$")).wait_for()
            driver.locator("#sign-code").fill(owner.locator("#code").inner_text());driver.locator("#sign-accept").check();driver.locator("#sign-confirm").click()
            driver.locator("#signed-step").wait_for()
            with engine.connect() as c:
                assert c.execute(text("SELECT driver,status FROM cars WHERE code='897'")).one()==("", "Свободна")
            if operational:
                assert not driver.locator("#photoact-link").is_visible()
                with driver.expect_download() as save:
                    driver.locator("#download-pdf").click()
                assert save.value.suggested_filename.endswith(".pdf")
            driver.locator("#photoact-link").click();driver.locator("#mileage").fill("12345");driver.locator("#fuel").select_option("1/2")
            for i,slot in enumerate(["front","rear","left","right","dash","interior","trunk"]):
                img=Image.new("RGB",(640,420),(40+i*20,80,100));ImageDraw.Draw(img).text((20,20),"SYNTHETIC "+slot,fill="white")
                path=tmp/(slot+".jpg");img.save(path);driver.locator("#photo-"+slot).set_input_files(str(path))
            driver.locator("#count").get_by_text(__import__("re").compile("7/7")).wait_for()
            driver.locator("#generate").click();driver.locator("#completed-status").wait_for()
            assert not driver.locator("#signing").is_visible()
            assert driver.locator("#demo-cabinet").get_attribute("href").startswith(origin+"/d#token=")
            if operational:
                assert not driver.locator("#demo-cabinet").is_visible()
                with driver.expect_download() as save:
                    driver.locator("#download-pdf").click()
                assert save.value.suggested_filename.endswith(".pdf")
            with driver.expect_response(lambda r:r.url.endswith("/api/d/me") and r.ok) as response:
                driver.locator("#demo-cabinet").click()
            assert response.value.json()["car"]["code"]=="897" and response.value.json()["pay_ready"] is True
            with engine.connect() as c:
                name,status,daily,weekly=c.execute(text("SELECT driver,status,daily_rent,weekly_payment FROM cars WHERE code='897'")).one()
                assert (status,daily,weekly)==("Работает",1857,13000)
                assert __import__("re").fullmatch(r"Водитель-[0-9A-F]{12}",name) if operational else name=="Служебный тест 897"
                assert c.execute(text("SELECT COUNT(*) FROM driver_wallet_transactions WHERE car_code='897' AND comment LIKE 'V7_START:%'")).scalar()==1
            assert not any("ТЕСТОВ" in body or "567890" in body or "data:image" in body for body in bodies)
            browser.close()
            print("PASS: "+("ID-only operational" if operational else "real-mode")+" isolated browser: one contract code, photo checklist, actual cabinet login, unchanged tariffs")
    finally:server.shutdown()
