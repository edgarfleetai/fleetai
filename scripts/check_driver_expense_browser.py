"""Owner receipt review from a mobile driver cabinet, with isolated SQLite."""
from pathlib import Path
import tempfile, os, threading, socket
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw
from fleetai.models import Base
import fleetai.auth_models
from dashboard.app import create_app

with tempfile.TemporaryDirectory() as root:
    tmp=Path(root); db_url="sqlite:///"+str(tmp/"synthetic.sqlite")
    engine=create_engine(db_url); Base.metadata.create_all(engine)
    with engine.begin() as s:
        s.execute(text("INSERT INTO auth_owners (id,username,password_hash) VALUES (1,'owner',:hash)"),
                  {"hash":generate_password_hash("synthetic-browser-password",method="pbkdf2:sha256:1000")})
        s.execute(text("INSERT INTO cars (id,code,brand,model,plate,status,driver,owner_type,daily_rent,weekly_payment,driver_deposit) VALUES (1,'897','Kia','Rio','TEST','Работает','Synthetic driver','own',1857,13000,0)"))
        s.execute(text("""INSERT INTO driver_wallet_transactions
            (driver_name,car_code,amount,transaction_type,source,comment,date) VALUES
            ('Previous driver','897',-5854,'daily_rent','system','previous rent','2026-12-01'),
            ('Synthetic driver','897',5854,'driver_change_balance','dispatcher','DRIVER_ASSIGN:synthetic; Previous driver -> Synthetic driver','2026-12-02'),
            ('Synthetic driver','897',0,'daily_rent','dispatcher','V7_START:2026-12-02','2026-12-02'),
            ('Synthetic driver','897',-23469,'daily_rent','system','current rent','2026-12-03')"""))
        s.execute(text("""INSERT INTO driver_debts (driver_name,car_code,original_amount,paid_amount,balance,status,reason,created_at)
            VALUES ('Synthetic driver','897',5854,0,5854,'open','Остаток кошелька при смене водителя с машины 897','2026-12-01')"""))
    sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
    origin=f"https://127.0.0.1:{port}"
    app=create_app({"TESTING":True,"SECRET_KEY":"x"*40,"DATABASE_URL":db_url,"PUBLIC_URL":origin,"WIALON_FETCH":lambda:([],None),"TBANK_READY":True})
    server=make_server("127.0.0.1",port,app,threaded=True,ssl_context="adhoc");threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/tmp/chromium"),args=["--no-sandbox"])
            owner=browser.new_context(ignore_https_errors=True).new_page()
            driver=browser.new_page(ignore_https_errors=True,viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            owner.goto(origin+"/login");owner.locator('input[name="username"]').fill("owner");owner.locator('input[name="password"]').fill("synthetic-browser-password")
            owner.get_by_role("button",name="Войти").click();owner.wait_for_url(origin+"/")
            url=owner.evaluate('''async()=>{const {csrf}=await fetch('/api/v4/fleet').then(r=>r.json());
                return (await fetch('/api/v4/cars/897/driver-link',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF':csrf},body:JSON.stringify({data:{}})}).then(r=>r.json())).url;}''')
            driver.goto(url);driver.locator("#go").click();driver.locator("#exAmt").wait_for()
            assert driver.locator("#amt").input_value()=="23469"
            assert driver.get_by_text("Остаток кошелька",exact=False).count()==0
            assert driver.get_by_text("Previous driver",exact=False).count()==0
            preview=owner.context.new_page();preview.goto(origin+"/d?code=897")
            preview.get_by_text("Долг",exact=False).first.wait_for()
            assert preview.get_by_text("Остаток кошелька",exact=False).count()==0
            preview.close()
            path=tmp/"receipt.jpg";im=Image.new("RGB",(640,400),"white");ImageDraw.Draw(im).text((40,40),"SYNTHETIC RECEIPT 700",fill="black");im.save(path)
            driver.locator("#exAmt").fill("700");driver.locator("#exCom").fill("Synthetic receipt");driver.locator("#exPhoto").set_input_files(str(path));driver.locator("#exSend").click()
            driver.locator("#exMsg").get_by_text("Отправлено на проверку.").wait_for()
            driver.locator("#exList").get_by_text("На проверке",exact=False).wait_for()
            owner.goto(origin+"/#alerts")
            owner.get_by_text("Новый чек на проверку").wait_for()
            owner.get_by_text("Новый чек на проверку").locator("xpath=../../..").get_by_role("link",name="Открыть").first.click()
            owner.get_by_text("Чеки на проверке").wait_for()
            row=owner.get_by_text("Synthetic receipt",exact=False).locator("xpath=../..")
            with owner.expect_popup() as popup:row.get_by_role("link",name="Фото").click()
            receipt=popup.value;receipt.wait_for_load_state();assert "/photo" in receipt.url
            owner.on("dialog",lambda d:d.accept());row.get_by_role("button",name="Утвердить").click()
            owner.get_by_text("Чеки на проверке").wait_for(state="hidden")
            driver.reload();driver.locator("#exList").get_by_text("Утверждено",exact=False).wait_for()
            with engine.connect() as c:
                assert c.execute(text("SELECT COUNT(*) FROM driver_wallet_transactions WHERE source='expense_claim' AND amount=700")).scalar()==1
                assert c.execute(text("SELECT COUNT(*) FROM operations")).scalar()==0
            browser.close()
            print("PASS: actual mobile cabinet expense JPEG → owner alert → rent receipt photo → approve exactly once; driver sees approved")
    finally:server.shutdown()
