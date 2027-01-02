"""Owner sets the real balance; drivers send expense receipts for approval."""
import io
from datetime import datetime

from flask import abort, jsonify, request, send_file
from sqlalchemy import func
from sqlalchemy.orm import Session

MAX_PHOTO = 1_500_000


def _view(c):
    return {"id": c.id, "car": c.car_code, "driver": c.driver_name, "amount": c.amount * 100,
            "comment": c.comment or "", "status": c.status, "date": c.created_at.isoformat(timespec="minutes")}


def _fail(message, status=400):
    return jsonify(ok=False, message=message), status


def register(app, engine, *, api_owner, write_guard, clear_cache, audit, writes_enabled):
    from fleetai import db as fleet_db
    from fleetai.auth import lock_driver_assignment
    from fleetai.models import Car, DriverExpenseClaim as Claim, DriverWalletTransaction as Tx
    from fleetai.routes import _sync_daily_rent

    if writes_enabled:
        Claim.__table__.create(fleet_db.engine, checkfirst=True)

    @app.post("/api/v4/rent/set")
    def rent_set():
        write_guard()
        data = (request.get_json(silent=True) or {}).get("data") or {}
        try:
            code = str(data["code"]).strip()
            target, daily = int(str(data["balance"]).strip()), int(str(data["daily"]).strip())
        except (KeyError, ValueError):
            return _fail("Нужны целые числа")
        if abs(target) > 1_000_000 or not 0 < daily <= 100_000:
            return _fail("Проверьте баланс и ставку")
        with fleet_db.Session() as s:
            lock_driver_assignment(s, code)
            car = s.query(Car).filter(func.trim(Car.code) == code).first()
            if not car or not (car.driver or "").strip():
                return _fail("На машине нет водителя")
            _sync_daily_rent(s, car, commit=False)          # everything up to today at the old rate
            s.flush()
            current = int(s.query(func.coalesce(func.sum(Tx.amount), 0))
                          .filter(func.trim(Tx.car_code) == code).scalar() or 0)
            car.daily_rent, car.weekly_payment = daily, daily * 7
            # Written even when nothing changes: payments before this moment are settled (payfix._start).
            s.add(Tx(car_code=car.code, driver_name=car.driver, amount=target - current,
                     transaction_type="correction", source="balance_set",
                     comment=f"Сверка: баланс {target} ₽, ставка {daily} ₽/сутки", date=datetime.now()))
            s.commit()
        audit("wallet_fix", f"Баланс {code} выставлен: {target} ₽, ставка {daily} ₽", car=code)
        clear_cache()
        return jsonify(ok=True, message=f"{code}: баланс {target} ₽ сохранён")

    @app.get("/api/v4/rent/claims")
    def rent_claims():
        api_owner()
        if not writes_enabled:
            return jsonify(ok=True, claims=[])
        with Session(engine) as s:
            rows = s.query(Claim).filter(Claim.status == "pending").order_by(Claim.id).all()
            return jsonify(ok=True, claims=[_view(c) for c in rows])

    @app.get("/api/v4/rent/claims/<int:claim_id>/photo")
    def rent_claim_photo(claim_id):
        api_owner()
        with Session(engine) as s:
            claim = s.get(Claim, claim_id)
            if not claim:
                abort(404)
            response = send_file(io.BytesIO(claim.photo), mimetype="image/jpeg")
            response.headers["Cache-Control"] = "private, no-store"
            return response

    @app.post("/api/v4/rent/claims/<int:claim_id>")
    def rent_claim_review(claim_id):
        write_guard()
        approve = ((request.get_json(silent=True) or {}).get("data") or {}).get("approve")
        if not isinstance(approve, bool):
            return _fail("Укажите решение по чеку")
        with fleet_db.Session() as s:
            claim = s.get(Claim, claim_id)
            if not claim:
                return _fail("Чек не найден", 404)
            code, amount = claim.car_code, claim.amount
            if approve:
                lock_driver_assignment(s, code)
                car = s.query(Car).filter(func.trim(Car.code) == code).first()
                if not car or car.driver != claim.driver_name:
                    return _fail("Водитель на машине сменился. Отклоните чек и рассчитайтесь отдельно.")
            # Conditional update: a double tap must not credit twice.
            if s.query(Claim).filter(Claim.id == claim_id, Claim.status == "pending").update(
                    {"status": "approved" if approve else "rejected"}) != 1:
                return _fail("Этот чек уже обработан", 409)
            if approve:
                s.add(Tx(car_code=code, driver_name=claim.driver_name, amount=amount,
                         transaction_type="expense_credit", source="expense_claim",
                         external_id=f"claim-{claim_id}", comment=claim.comment, date=datetime.now()))
            s.commit()
        audit("wallet_fix", f"Чек {code} на {amount} ₽ " + ("утверждён" if approve else "отклонён"), car=code)
        clear_cache()
        return jsonify(ok=True, message="Зачислено на баланс" if approve else "Чек отклонён")


def register_driver(app, *, open_car, gone, csrf_ok, writes_enabled):
    from fleetai import db as fleet_db
    from fleetai.models import DriverExpenseClaim as Claim

    @app.route("/api/d/expense", methods=["GET", "POST"])
    def driver_expense():
        if not writes_enabled:
            return _fail("Чеки временно недоступны", 503)
        if (request.content_length or 0) > MAX_PHOTO + 10_000:
            return _fail("Фото слишком большое", 413)
        with fleet_db.Session() as s:
            car, row = open_car(s)
            if car is None:
                return gone()
            mine = s.query(Claim).filter(Claim.car_code == car.code.strip(), Claim.driver_name == car.driver)
            if request.method == "GET":
                return jsonify(ok=True, claims=[_view(c) for c in mine.order_by(Claim.id.desc()).limit(10)])
            if not csrf_ok(row):
                abort(403)
            comment = request.form.get("comment", "").strip()[:200]
            try:
                amount = int(request.form.get("amount", ""))
            except ValueError:
                amount = 0
            upload = request.files.get("photo")
            photo = upload.read(MAX_PHOTO + 1) if upload else b""
            if not 0 < amount <= 200_000 or not comment:
                return _fail("Укажите сумму и на что потратили")
            if not photo.startswith(b"\xff\xd8\xff") or len(photo) > MAX_PHOTO:
                return _fail("Приложите фото")
            if mine.filter(Claim.status == "pending").count() >= 10:
                return _fail("Уже 10 чеков на проверке, дождитесь решения")
            s.add(Claim(car_code=car.code.strip(), driver_name=car.driver, amount=amount,
                        comment=comment, photo=photo))
            s.commit()
        return jsonify(ok=True)
