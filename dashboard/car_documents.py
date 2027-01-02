"""Owner-only vehicle facts and existing license downloads.

The original contract registry remains authoritative for contract issuance.
This read-only view never uploads documents or changes financial records.
"""
from io import BytesIO

from flask import abort, jsonify, send_file
from sqlalchemy import inspect, text


def register(app, engine, api_owner):
    def row_for(conn, code):
        from .data import RETIRED_CODES, MISSING_CARS
        if code in RETIRED_CODES:
            abort(404)
        row = conn.execute(text("SELECT code,brand,model,year,plate FROM cars WHERE code=:code"),
                           {"code": code}).mappings().first()
        if row:
            return dict(row)
        missing = next((v for v in MISSING_CARS if v["code"] == code), None)
        if missing:
            return {"code": code, "plate": missing["plate"], "brand": missing["model"],
                    "model": "", "year": None}
        abort(404)

    def license_row(conn, code, with_data=False):
        if not inspect(conn).has_table("vehicle_documents"):
            return None
        fields = "license_filename,uploaded_at" + (",license_data" if with_data else "")
        return conn.execute(text(f"SELECT {fields} FROM vehicle_documents WHERE car_code=:code"),
                            {"code": code}).mappings().first()

    @app.get("/owner-car-documents.js")
    def car_documents_script():
        api_owner()
        from pathlib import Path
        return send_file(Path(__file__).parent / "static" / "owner-car-documents.js", mimetype="application/javascript", max_age=0)

    @app.get("/api/v4/cars/<code>/documents")
    def car_documents(code):
        api_owner()
        from fleetai.routes import _contract_vehicle, _contract_owner
        with engine.connect() as conn:
            car = row_for(conn, code)
            license = license_row(conn, code)
        verified = _contract_vehicle(code)
        ownership = _contract_owner(code)
        # Keep discrepancies explicit; do not silently substitute stale plates.
        record = {"car_code": code, "car_make": verified.get("car_make") or car["brand"] or "",
                  "car_model": verified.get("car_model") or car["model"] or "",
                  "car_year": verified.get("car_year") or car["year"] or "",
                  "car_plate": verified.get("car_plate") or car["plate"] or "",
                  "car_vin": verified.get("car_vin", ""), "car_sts": verified.get("car_sts", ""),
                  "color": "", "authority": ownership["basis"] if ownership["basis"] != "Не указано" else "",
                  "authority_verified": bool(ownership["owner"]), "authority_expiry": "",
                  "plate_in_fleet": car["plate"] or "",
                  "license_present": bool(license)}
        return jsonify(ok=True, record=record)

    @app.get("/api/v4/cars/<code>/documents/license")
    def existing_license(code):
        api_owner()
        with engine.connect() as conn:
            row_for(conn, code)
            license = license_row(conn, code, with_data=True)
        if not license:
            abort(404)
        return send_file(BytesIO(bytes(license["license_data"])), as_attachment=True,
                         download_name=f"license-{code}.pdf", mimetype="application/pdf", max_age=0)
