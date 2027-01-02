from sqlalchemy import create_engine, text
from test_dashboard_ai import make_app
from test_dashboard_v4 import BASE, fin_dash, login  # noqa: F401


def test_owner_private_vehicle_records(fin_dash):
    app = make_app(fin_dash.engine_url)
    guest = app.test_client()
    url = "/api/v4/cars/621/documents"
    assert guest.get(url, base_url=BASE).status_code == 401
    assert guest.get("/owner-car-documents.js", base_url=BASE).status_code == 401
    assert guest.get(url+"/license", base_url=BASE).status_code == 401
    owner = app.test_client()
    login(owner)
    result = owner.get(url, base_url=BASE)
    assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
    facts = result.get_json()["record"]
    assert facts["car_vin"] and facts["car_sts"] and facts["authority_verified"]
    assert facts["color"] == "" and facts["authority_expiry"] == ""
    assert "owner_name" not in facts
    assert owner.get("/api/v4/cars/119/documents", base_url=BASE).status_code == 404
    assert owner.get("/api/v4/cars/NOT-A-CAR/documents", base_url=BASE).status_code == 404
    assert owner.get("/owner-car-documents.js", base_url=BASE).status_code == 200
    assert owner.get(url+"/license", base_url=BASE).status_code == 404
    # Synthetic existing license: owner read uses the old table, never writes.
    eng = create_engine(fin_dash.engine_url)
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS vehicle_documents (car_code TEXT PRIMARY KEY, license_filename TEXT, license_data BYTEA, uploaded_at TEXT)"))
        conn.execute(text("INSERT INTO vehicle_documents (car_code,license_filename,license_data,uploaded_at) VALUES ('621','test.pdf',:p,'2026-01-01')"),{"p":b"%PDF-1.4 synthetic"})
    assert owner.get(url, base_url=BASE).get_json()["record"]["license_present"]
    r = owner.get(url+"/license", base_url=BASE)
    assert r.status_code == 200 and r.data == b"%PDF-1.4 synthetic"
    assert "attachment" in r.headers["Content-Disposition"]
