"""Owner remembers login after a browser restart on an isolated local database."""
import os
import tempfile
import threading
from pathlib import Path
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from fleetai.models import Base
import fleetai.auth_models
from dashboard.app import create_app

with tempfile.TemporaryDirectory() as root:
    tmp = Path(root)
    db_url = "sqlite:///" + str(tmp / "synthetic.sqlite")
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    password = "Synthetic owner browser password"
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO auth_owners (id,username,password_hash) VALUES (1,'owner',:hash)"),
                     {"hash": generate_password_hash(password, method="pbkdf2:sha256:1000")})
    app = create_app({"TESTING": True, "SECRET_KEY": "x"*40, "DATABASE_URL": db_url,
                      "PUBLIC_URL": "https://127.0.0.1", "WIALON_FETCH": lambda:([],None)})
    server = make_server("127.0.0.1", 0, app, threaded=True, ssl_context="adhoc")
    origin = f"https://127.0.0.1:{server.server_port}"
    app.config["PUBLIC_URL"] = origin
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            def browser():
                return pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/tmp/chromium"),
                                         args=["--no-sandbox"])
            def device(b, state=None):
                return b.new_context(ignore_https_errors=True, viewport={"width":390,"height":844},
                                     is_mobile=True,has_touch=True,storage_state=state)
            b = browser()
            ctx = device(b)
            page = ctx.new_page()
            page.goto(origin+"/login")
            page.locator('input[name="username"]').fill("owner")
            page.locator('input[name="password"]').fill(password)
            assert page.locator('input[name="remember"]').is_checked()
            page.get_by_role("button",name="Войти").click()
            page.wait_for_url(origin+"/")
            cookie=next(c for c in ctx.cookies() if c["name"]=="__Host-fa4")
            assert cookie["httpOnly"] and cookie["secure"] and cookie["expires"]>0
            tab=ctx.new_page()
            assert tab.goto(origin+"/").status==200 and tab.url==origin+"/"
            # Serverless headless Chromium has no durable profile store. Restore
            # only this synthetic browser's persistent cookies to simulate reopen.
            state=ctx.storage_state()
            state["cookies"]=[c for c in state["cookies"] if c["expires"]>0]
            b.close()
            b=browser()
            ctx=device(b,state)
            page=ctx.new_page()
            response=page.goto(origin+"/")
            assert response.status==200 and page.url==origin+"/"
            with page.expect_response(lambda r:r.url.endswith("/logout") and r.ok):
                page.get_by_role("button",name="Выйти").click()
            page.wait_for_url(origin+"/login")
            assert not any(c["name"]=="__Host-fa4" and c["expires"]>0 for c in ctx.cookies())
            page.goto(origin+"/")
            assert page.url==origin+"/login"
            b.close()
            print("PASS: remembered login across tabs and restored persistent cookie; logout clears access")
    finally:
        server.shutdown()
