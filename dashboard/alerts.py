"""Owner notification center + safe driver alerts; never changes accounting."""
import hmac
import os
import time
from datetime import datetime, date
from zoneinfo import ZoneInfo
from flask import abort, jsonify, request
from sqlalchemy import Column, Integer, String, Float, Boolean, func, inspect, select, text, UniqueConstraint
from sqlalchemy.orm import declarative_base, Session

from fleetai import auth
from fleetai.models import Car, Downtime, DriverWalletTransaction as Tx, DriverExpenseClaim as Claim
from . import data, fines

Base = declarative_base()
MSK = ZoneInfo("Europe/Moscow")
GROUPS = ("balance", "repairs", "fleet")
DEFAULTS = dict(balance=True, repairs=True, fleet=True, driver_balance=True, driver_service=True, driver_payment=True)
DEADLINE_KINDS = ("repair", "insurance", "inspection", "license", "other")


class Settings(Base):
    __tablename__ = "dashboard_alert_settings"
    id = Column(Integer, primary_key=True)
    balance = Column(Boolean, nullable=False, default=True)
    repairs = Column(Boolean, nullable=False, default=True)
    fleet = Column(Boolean, nullable=False, default=True)
    driver_balance = Column(Boolean, nullable=False, default=True)
    driver_service = Column(Boolean, nullable=False, default=True)
    driver_payment = Column(Boolean, nullable=False, default=True)


class Deadline(Base):
    __tablename__ = "dashboard_alert_deadlines"
    __table_args__ = (UniqueConstraint("car_code", "kind", "label"),)
    id = Column(Integer, primary_key=True)
    car_code = Column(String(32), nullable=False)
    kind = Column(String(32), nullable=False)
    label = Column(String(120), nullable=False, default="")
    due_date = Column(String(10), nullable=False)


class DriverState(Base):
    __tablename__ = "dashboard_driver_alert_state"
    endpoint_hash = Column(String(64), primary_key=True)
    category = Column(String(20), primary_key=True)
    session_hash = Column(String(64), nullable=False)
    signature = Column(String(80), nullable=False, default="")
    day = Column(String(10), nullable=False, default="")
    last_attempt = Column(Float, nullable=False, default=0)


def setup(write_engine):
    Base.metadata.create_all(write_engine, checkfirst=True)


def settings(s):
    if not inspect(s.connection()).has_table(Settings.__tablename__):
        return dict(DEFAULTS)
    row = s.get(Settings, 1)
    return {k: bool(getattr(row, k)) if row else v for k,v in DEFAULTS.items()}


def deadlines(s):
    if not inspect(s.connection()).has_table(Deadline.__tablename__):
        return []
    return [{"id":x.id, "car":x.car_code,"kind":x.kind,"label":x.label,"due_date":x.due_date}
            for x in s.scalars(select(Deadline).order_by(Deadline.due_date, Deadline.id)).all()]


def item(id, group, car, severity, title, detail, href, **kw):
    return dict(id=id,group=group,car=car,severity=severity,title=title,detail=detail,href=href,**kw)


def rub(k):
    return f"{k/100:,.2f}".replace(",", " ").replace(".00", "").replace(".", ",") + " ₽"


def active_status(status, driver):
    # Explicit working status, not a substring that matches "не работает".
    return bool(str(driver or "").strip() and str(status or "").strip().casefold() in
                ("работает","в аренде","в работе","активна","активный","активен","working","active","rented"))


def paused_codes(s, now):
    today = now.date()
    rows = s.execute(select(Downtime.car_code, Downtime.start_date, Downtime.end_date, Downtime.active)).all()
    result = {str(r.car_code).strip() for r in rows if (r.start_date is None or r.start_date.date() <= today)
              and (r.end_date is None or r.end_date.date() > today or (r.end_date.date()==today and r.active==1))}
    if inspect(s.connection()).has_table("auto_rent_vehicle_settings"):
        result.update(str(r[0]).strip() for r in s.execute(text(
            "SELECT car_code FROM auto_rent_vehicle_settings WHERE enabled=0")))
    return result


def level(wallet, daily):
    if daily <= 0:
        return ""
    if wallet < 0:
        return "negative"
    if wallet == 0:
        return "zero"
    if wallet <= daily:
        return "one_day"
    if wallet <= daily*2:
        return "two_days"
    return ""


LEVEL_TEXT = {
    "negative":"Баланс ушёл в минус",
    "zero":"Баланс закончился",
    "one_day":"Аренда покрыта примерно на день",
    "two_days":"Аренда покрыта примерно на два дня",
}


def balance_rules(rentals, paused, now):
    out=[]
    day=now.date().isoformat()
    for r in rentals:
        code=str(r.get("code") or "")
        if code in paused or not active_status(r.get("status"),r.get("driver")):
            continue
        wallet=int(r.get("wallet") or 0)
        daily=int(r.get("daily_rent") or 0)
        # An outdated rental ledger must not trigger collection notices.
        if daily and r.get("accrued_to") != day:
            out.append(item("accrual:"+code,"balance",code,"warning",
                            "Проверьте начисление аренды",
                            "Нет подтверждённого начисления за сегодня. Напоминание водителю о балансе отложено.","#rent"))
            continue
        lev=level(wallet,daily)
        if lev:
            out.append(item("balance:"+code,"balance",code,"critical" if lev in ("negative","zero") else "warning",
                            LEVEL_TEXT[lev],f"Баланс по учёту: {rub(wallet)}; аренда {rub(daily)}/сутки.","#rent",
                            driver=True,level=lev,deficit=max(0,-wallet),daily_rent=daily))
        if r.get("is_overdue") and int(r.get("overdue_total") or 0)>0:
            # Distinct obligation: not added to the wallet deficit.
            out.append(item("period:"+code,"balance",code,"critical","Просрочен расчётный период",
                            f"Просрочка по графику: {rub(int(r['overdue_total']))}. Не суммировать с балансом без сверки.",
                            "#rent"))
    return out


def driver_cards(s, car, oil_data, now):
    if not active_status(car.status,car.driver) or car.code in paused_codes(s,now):
        return []
    from fleetai.routes import effective_daily_rent
    daily=int(effective_daily_rent(car) or 0)
    wallet=int(s.scalar(select(func.coalesce(func.sum(Tx.amount),0)).where(func.trim(Tx.car_code)==car.code)) or 0)
    day=now.date().isoformat()
    # Posted daily charge for current assignment, not a debt based on stale data.
    charged=s.query(Tx.id).filter(Tx.car_code==car.code,Tx.driver_name==car.driver,
        Tx.transaction_type=="daily_rent",Tx.comment=="DAILY_RENT:"+day).first()
    cfg=settings(s)
    cards=[]
    lev=level(wallet,daily) if charged and cfg["driver_balance"] else ""
    if lev:
        cards.append(dict(kind="balance",signature=lev,title=LEVEL_TEXT[lev],
                          detail=f"Баланс: {rub(wallet*100)}. Пополните кабинет, если требуется."))
    oil=next((x.get("oil") for x in (oil_data or {}).get("cars",[]) if x.get("code")==car.code),None)
    if cfg["driver_service"] and oil and oil.get("status") in ("soon","overdue") and isinstance(oil.get("due_in_km"),int):
        n=oil["due_in_km"]
        cards.append(dict(kind="service",signature=str(oil.get("date") or "")+":"+oil["status"],
                          title="Пора согласовать замену масла",
                          detail=(f"Осталось примерно {n} км." if n>0 else "Интервал ТО достигнут.")+" Свяжитесь с диспетчером."))
    return cards


def collect(engine, rentals, service_data, repairs_data, positions_data, finance_data, now=None):
    """Pure owner alert report. Component reads must not write or trigger accrual."""
    from . import alert_repairs, alert_fleet
    now=now or datetime.now(MSK)
    with Session(engine) as s:
        cfg=settings(s)
        ds=deadlines(s)
        paused=paused_codes(s,now)
        # Pending receipts are business actions, not balance warnings. Show even
        # when balance reminders are turned off. Never include personal details.
        receipt_rows = s.execute(select(Claim.id, Claim.car_code, Claim.amount)
            .where(Claim.status == "pending").order_by(Claim.id)).all() if inspect(s.connection()).has_table(Claim.__tablename__) else []
    groups=[item("expense:"+str(cid),"balance",code,"warning",
                 "Новый чек на проверку",f"Расход {rub(amount*100)}. Проверьте фото и примите решение.","#rent")
            for cid,code,amount in receipt_rows]
    if cfg["balance"]:
        groups += balance_rules(rentals,paused,now)
    if cfg["repairs"]:
        groups += alert_repairs.collect(engine,rentals,service_data,repairs_data,ds,now)
    if cfg["fleet"]:
        groups += alert_fleet.collect(engine,rentals,positions_data,finance_data,ds,now)
    order={"critical":0,"warning":1,"info":2}
    unique={a["id"]:a for a in groups}
    return sorted(unique.values(), key=lambda a:(order.get(a.get("severity"),9),a["group"],a.get("car",""),a["id"]))


def register(app, read_engine, write_engine, *, enabled, api_owner, write_guard, load_summary):
    def need_write():
        write_guard()
        if not enabled:
            abort(503)

    @app.get("/api/v4/alerts")
    def owner_alerts():
        api_owner()
        if not enabled:
            return jsonify(ok=False,message="Центр уведомлений временно недоступен"),503
        return jsonify(ok=True, **load_summary())

    @app.get("/api/integrations/alerts/v1/summary")
    def integration_alerts():
        token=app.config.get("ALERTS_READ_TOKEN") or os.getenv("DASHBOARD_ALERTS_READ_TOKEN") or ""
        raw=request.headers.get("Authorization","")
        if not enabled or len(token)<32 or not raw.isascii() or not hmac.compare_digest(raw,"Bearer "+token):
            abort(403)
        # Scope restricts the integration to the action summary, not underlying records,
        # settings, documents, financial APIs or driver identity.
        report=load_summary()
        return jsonify(ok=True,alerts=report["alerts"],generated_at=report["generated_at"],sources=report["sources"])

    @app.get("/api/v4/alerts/settings")
    def owner_alert_settings():
        api_owner()
        if not enabled:
            abort(503)
        with Session(read_engine) as s:
            return jsonify(ok=True, settings=settings(s))

    @app.post("/api/v4/alerts/settings")
    def save_settings():
        need_write()
        payload=(request.get_json(silent=True) or {}).get("data") or {}
        if not isinstance(payload,dict) or not set(payload).issubset(DEFAULTS) or any(type(v) is not bool for v in payload.values()):
            return jsonify(ok=False,message="Неверные настройки"),400
        with Session(write_engine) as s:
            row=s.get(Settings,1)
            if row is None:
                row=Settings(id=1,**DEFAULTS);s.add(row)
            for k,v in payload.items():setattr(row,k,v)
            s.commit()
        return jsonify(ok=True)

    @app.post("/api/v4/alerts/deadlines")
    def save_deadline():
        need_write()
        payload=(request.get_json(silent=True) or {}).get("data") or {}
        if not isinstance(payload,dict):
            return jsonify(ok=False,message="Неверные данные"),400
        code=str(payload.get("car") or "").strip()
        kind=str(payload.get("kind") or "")
        label=str(payload.get("label") or "").strip()[:120]
        try: due=date.fromisoformat(str(payload.get("due_date"))).isoformat()
        except ValueError:return jsonify(ok=False,message="Укажите дату"),400
        if kind not in DEADLINE_KINDS or not code or (kind=="other" and not label):
            return jsonify(ok=False,message="Укажите машину, тип и название"),400
        with Session(write_engine) as s:
            if not s.scalar(select(Car.code).where(Car.code==code)):
                return jsonify(ok=False,message="Машина не найдена"),404
            row=s.query(Deadline).filter_by(car_code=code,kind=kind,label=label).first()
            if row is None: row=Deadline(car_code=code,kind=kind,label=label);s.add(row)
            row.due_date=due
            s.commit()
        return jsonify(ok=True)

    @app.post("/api/v4/alerts/deadlines/<int:did>/delete")
    def delete_deadline(did):
        need_write()
        with Session(write_engine) as s:
            row=s.get(Deadline,did)
            if row:s.delete(row);s.commit()
        return jsonify(ok=True)


def _state(s, sub, category):
    row=s.get(DriverState,(sub.endpoint_hash,category))
    if row is None:
        row=DriverState(endpoint_hash=sub.endpoint_hash,category=category,session_hash=sub.session_hash);s.add(row)
        s.flush()
    if row.session_hash!=sub.session_hash:
        row.session_hash=sub.session_hash
        row.signature=row.day=""
        row.last_attempt=0
    return row


def enable_driver(s, sub):
    """New alert types require explicit enrollment with the updated service worker."""
    row=_state(s,sub,"enabled")
    row.signature="v2"


def notify_drivers(app, engine, service_data, now=None, sender=None):
    """Persist only delivery state. All wallet/vehicle reads are observational."""
    if not fines.push_config(app):return 0
    now=now or datetime.now(MSK);day=now.date().isoformat()
    sent=0
    with Session(engine) as s: ids=s.scalars(select(fines.PushSub.endpoint_hash)).all()
    for key in ids:
        with Session(engine) as s:
            sub=s.get(fines.PushSub,key)
            if sub is None:continue
            principal=auth.Principal("driver",sub.car_code,session_hash=sub.session_hash)
            car=auth.lock_driver_financial_car(s,principal,sub.car_code)
            sub=s.scalar(select(fines.PushSub).where(fines.PushSub.endpoint_hash==key).with_for_update().execution_options(populate_existing=True))
            if (not sub or not car or principal.session_hash!=sub.session_hash or sub.driver_name!=car.driver
                    or sub.epoch!=auth._epoch(s,car.code) or not fines.valid_endpoint(sub.endpoint)):
                continue
            enrolled=s.get(DriverState,(sub.endpoint_hash,"enabled"))
            if not enrolled or enrolled.session_hash!=sub.session_hash or enrolled.signature!="v2":
                continue
            cards={x["kind"]:x for x in driver_cards(s,car,service_data,now)}
            cfg=settings(s)
            for category in ("balance","service","payment"):
                st=_state(s,sub,category)
                if category=="payment":
                    latest=s.scalar(select(func.max(Tx.id)).where(Tx.car_code==car.code,Tx.driver_name==car.driver,
                       Tx.amount>0,Tx.transaction_type.in_(("bank_payment","dispatcher_topup","topup"))))
                    sig=str(latest or 0)
                    if not st.signature or not cfg["driver_payment"]:
                        st.signature=sig;continue # don't send historical receipts
                    pending=sig!=st.signature and sig!="0"
                else:
                    sig=cards.get(category,{}).get("signature","")
                    if not sig:
                        st.signature=st.day="";continue
                    urgent=category=="balance" and sig in ("negative","zero")
                    pending=sig!=st.signature or (urgent and st.day!=day and now.hour>=9)
                if not pending or now.timestamp()-(st.last_attempt or 0)<1800:continue
                st.last_attempt=now.timestamp()
                try:
                    (sender or fines.send_push)(app,sub,kind=category)
                except Exception as exc:
                    status=getattr(getattr(exc,"response",None),"status_code",None)
                    if status in (404,410):s.delete(sub);break
                    continue
                st.signature=sig;st.day=day;sent+=1
            s.commit()
    return sent
