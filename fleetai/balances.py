"""Balances page for the owner and expense receipts from drivers."""
import io

from flask import g, jsonify, request, send_file, render_template_string

from .auth import issue_driver_link, revoke_driver_links
from .db import Session
from .models import Car, DriverExpenseClaim as Claim, DriverWalletTransaction as Tx
from .routes import bp, driver_wallet_snapshot, moscow_now
from .utils import find_car, normalize_code

MAX_PHOTO = 1_500_000


def _fail(message, status=400):
    return jsonify(ok=False, message=message), status


def _amount(value):
    try:
        return int(str(value).strip())
    except ValueError:
        return 0


def _claim(c):
    return {"id": c.id, "car": c.car_code, "driver": c.driver_name, "amount": c.amount,
            "comment": c.comment or "", "status": c.status,
            "date": c.created_at.strftime("%d.%m %H:%M")}


@bp.get("/api/balances-overview")
def api_balances_overview():
    with Session() as s:
        cars = []
        for car in s.query(Car).order_by(Car.code).all():
            snap = driver_wallet_snapshot(s, car)
            cars.append({"code": normalize_code(car.code), "driver": car.driver or "",
                         "balance": snap["balance"], "debt": snap["separate_debt"]})
        pending = s.query(Claim).filter(Claim.status == "pending").order_by(Claim.id).all()
        return jsonify(ok=True, cars=cars, claims=[_claim(c) for c in pending])


@bp.get("/api/balances-history/<code>")
def api_balances_history(code):
    with Session() as s:
        car = find_car(s, normalize_code(code))
        if not car:
            return _fail("Машина не найдена", 404)
        return jsonify(ok=True, items=driver_wallet_snapshot(s, car)["transactions"])


@bp.post("/api/balances-adjust")
def api_balances_adjust():
    data = request.get_json(silent=True) or {}
    amount, comment = _amount(data.get("amount")), str(data.get("comment") or "").strip()[:200]
    if not amount or abs(amount) > 1_000_000 or not comment:
        return _fail("Нужны сумма (можно с минусом) и причина")
    with Session() as s:
        car = find_car(s, normalize_code(data.get("code") or ""))
        if not car or not car.driver:
            return _fail("На машине нет водителя")
        s.add(Tx(car_code=normalize_code(car.code), driver_name=car.driver, amount=amount,
                 transaction_type="adjustment", source="balance_page",
                 comment="Корректировка: " + comment, date=moscow_now().replace(tzinfo=None)))
        s.commit()
    return jsonify(ok=True)


@bp.post("/api/balances-set")
def api_balances_set():
    """Owner states what the balance really is today; rent keeps accruing from it."""
    data = request.get_json(silent=True) or {}
    try:
        target = int(str(data.get("balance")).strip())
        daily = int(str(data.get("daily")).strip())
    except ValueError:
        return _fail("Нужны целые числа")
    if abs(target) > 1_000_000 or not 0 < daily <= 100_000:
        return _fail("Проверьте баланс и ставку")
    with Session() as s:
        car = find_car(s, normalize_code(data.get("code") or ""))
        if not car or not car.driver:
            return _fail("На машине нет водителя")
        # Accrue everything up to today at the old rate before comparing.
        current = driver_wallet_snapshot(s, car)["balance"]
        car.daily_rent, car.weekly_payment = daily, daily * 7
        if target != current:
            s.add(Tx(car_code=normalize_code(car.code), driver_name=car.driver, amount=target - current,
                     transaction_type="adjustment", source="balance_page",
                     comment=f"Сверка: баланс {target} ₽, ставка {daily} ₽/сутки",
                     date=moscow_now().replace(tzinfo=None)))
        s.commit()
    return jsonify(ok=True)


@bp.post("/api/balances-delete/<int:tx_id>")
def api_balances_delete(tx_id):
    with Session() as s:
        row = s.get(Tx, tx_id)
        if not row or row.source != "balance_page":
            return _fail("Удалить можно только корректировку с этой страницы")
        s.delete(row)
        s.commit()
    return jsonify(ok=True)


@bp.post("/api/balances-link")
def api_balances_link():
    data = request.get_json(silent=True) or {}
    code = normalize_code(data.get("code") or "")
    with Session() as s:
        if data.get("revoke"):
            revoke_driver_links(s, code)
            s.commit()
            return jsonify(ok=True)
        try:
            raw, _ = issue_driver_link(s, code)
        except ValueError as error:
            return _fail(str(error))
        s.commit()
    return jsonify(ok=True, url=request.host_url.replace("http://", "https://") + "auth/driver#token=" + raw)


@bp.post("/api/balances-claim/<int:claim_id>")
def api_balances_review(claim_id):
    approve = bool((request.get_json(silent=True) or {}).get("approve"))
    with Session() as s:
        claim = s.get(Claim, claim_id)
        if not claim:
            return _fail("Чек не найден", 404)
        if approve:
            car = find_car(s, claim.car_code)
            if not car or car.driver != claim.driver_name:
                return _fail("Водитель на машине сменился. Отклоните чек и рассчитайтесь отдельно.")
        # Conditional update: a double tap must not credit the money twice.
        changed = s.query(Claim).filter(Claim.id == claim_id, Claim.status == "pending").update(
            {"status": "approved" if approve else "rejected"})
        if changed != 1:
            return _fail("Этот чек уже обработан", 409)
        if approve:
            s.add(Tx(car_code=claim.car_code, driver_name=claim.driver_name, amount=claim.amount,
                     transaction_type="expense_credit", source="expense_claim",
                     external_id=f"claim-{claim.id}", comment="Расход водителя: " + claim.comment,
                     date=moscow_now().replace(tzinfo=None)))
        s.commit()
    return jsonify(ok=True)


@bp.get("/balance-receipt/<int:claim_id>")
def balance_receipt(claim_id):
    with Session() as s:
        claim = s.get(Claim, claim_id)
        if not claim:
            return _fail("Нет фото", 404)
        return send_file(io.BytesIO(claim.photo), mimetype="image/jpeg")


@bp.route("/driver-expense", methods=["GET", "POST"])
def driver_expense():
    code = normalize_code(request.args.get("code") or "")
    with Session() as s:
        car = find_car(s, code)
        if not car or not car.driver:
            return _fail("На машине нет водителя", 404)
        mine = s.query(Claim).filter(Claim.car_code == code, Claim.driver_name == car.driver)
        if request.method == "POST":
            if (request.content_length or 0) > MAX_PHOTO + 10_000:
                return _fail("Фото слишком большое", 413)
            amount = _amount(request.form.get("amount"))
            comment = request.form.get("comment", "").strip()[:200]
            upload = request.files.get("photo")
            photo = upload.read(MAX_PHOTO + 1) if upload else b""
            if not 0 < amount <= 200_000 or not comment:
                return _fail("Укажите сумму и на что потратили")
            if not photo.startswith(b"\xff\xd8\xff") or len(photo) > MAX_PHOTO:
                return _fail("Приложите фото")
            if mine.filter(Claim.status == "pending").count() >= 10:
                return _fail("Уже 10 чеков на проверке, дождитесь решения")
            s.add(Claim(car_code=code, driver_name=car.driver, amount=amount,
                        comment=comment, photo=photo))
            s.commit()
            return jsonify(ok=True)
        claims = [_claim(c) for c in mine.order_by(Claim.id.desc()).limit(10)]
    return render_template_string(HEAD + DRIVER, code=code, claims=claims)


@bp.get("/balances")
def balances_page():
    return render_template_string(HEAD + OWNER)


HEAD = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Балансы</title><style>
body{font:16px -apple-system,sans-serif;margin:0 auto;padding:14px;max-width:560px;background:#f4f7f6;color:#17211d}
.c{background:#fff;border-radius:14px;padding:14px;margin:10px 0}.r{color:#c23b32}.g{color:#14804a}
button,input{font:inherit;padding:11px;border:1px solid #ccd5d1;border-radius:10px;margin:4px 4px 0 0;box-sizing:border-box}
input{width:100%}img{max-width:100%}summary{font-size:18px}</style></head><body>"""

OWNER = """<a href="/">← Автопарк</a><h2>Балансы</h2><div id="top">Загрузка…</div><div id="claims"></div><div id="cars"></div>
<script>
const $=id=>document.getElementById(id),rub=n=>Number(n).toLocaleString('ru-RU')+' ₽';
const esc=t=>String(t).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
async function api(url,body){try{const r=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{}),d=await r.json();
if(!d.ok){alert(d.message||d.error||'Ошибка');return null}return d}catch(e){alert('Нет связи. Обновите страницу и проверьте, записалась ли операция.');return null}}
async function load(){const d=await api('/api/balances-overview');if(!d)return;
const owed=d.cars.reduce((s,c)=>s+Math.max(-c.balance,0)+c.debt,0);
$('top').innerHTML='Водители должны всего: <b class="r">'+rub(owed)+'</b>';
$('claims').innerHTML=d.claims.map(x=>`<div class="c"><b>Чек: ${esc(x.car)} · ${esc(x.driver)}</b><br>${rub(x.amount)} · ${esc(x.comment)} · ${x.date}<br><a href="/balance-receipt/${x.id}" target="_blank">Открыть фото</a><br><button onclick="review(${x.id},true)">Утвердить</button><button onclick="review(${x.id},false)">Отклонить</button></div>`).join('');
$('cars').innerHTML=d.cars.map(c=>`<details class="c"><summary>${esc(c.code)} · ${esc(c.driver||'без водителя')} <b class="${c.balance<0?'r':'g'}">${rub(c.balance)}</b>${c.debt?` <span class="r">долг ${rub(c.debt)}</span>`:''}</summary>${c.driver?`
<button data-c="${esc(c.code)}" onclick="topup(this.dataset.c)">Пополнить</button><button data-c="${esc(c.code)}" onclick="setBalance(this.dataset.c)">Выставить баланс</button><button data-c="${esc(c.code)}" onclick="adjust(this.dataset.c)">Корректировать</button><button data-c="${esc(c.code)}" onclick="link(this.dataset.c)">Ссылка водителю</button><button data-c="${esc(c.code)}" onclick="off(this.dataset.c)">Отключить ссылки</button>`:''}
<button data-c="${esc(c.code)}" onclick="hist(this)">История</button><div></div></details>`).join('')}
async function done(p){if(await p)load()}
function review(id,approve){if(confirm(approve?'Утвердить и зачислить на баланс?':'Отклонить чек?'))done(api('/api/balances-claim/'+id,{approve}))}
function topup(code){const amount=prompt('Сумма пополнения, ₽');if(amount&&confirm(`Пополнить ${code} на ${amount} ₽?`))done(api('/api/driver-wallet/topup',{car_code:code,amount,payment_method:'cash'}))}
function adjust(code){const amount=prompt('Сумма, ₽ (с минусом — списать)');if(!amount)return;const comment=prompt('Причина');if(comment)done(api('/api/balances-adjust',{code,amount,comment}))}
function setBalance(code){const balance=prompt('Какой баланс СЕГОДНЯ, ₽ (долг с минусом, например -4000)');if(balance===null||balance==='')return;const daily=prompt('Аренда в сутки, ₽');if(daily&&confirm(`${code}: баланс ${balance} ₽, аренда ${daily} ₽ в сутки. Сохранить?`))done(api('/api/balances-set',{code,balance,daily}))}
async function link(code){const d=await api('/api/balances-link',{code});if(d)prompt('Скопируйте и отправьте водителю (24 часа, один вход)',d.url)}
async function off(code){if(confirm('Отключить доступ по ссылкам?')&&await api('/api/balances-link',{code,revoke:true}))alert('Отключено')}
async function hist(b){const d=await api('/api/balances-history/'+encodeURIComponent(b.dataset.c));if(!d)return;
b.nextElementSibling.innerHTML=d.items.map(t=>`<p>${t.date}: <b>${rub(t.amount)}</b> ${esc(t.comment)} ${t.source==='balance_page'?`<button onclick="if(confirm('Удалить?'))done(api('/api/balances-delete/${t.id}',{}))">Удалить</button>`:''}</p>`).join('')||'Пусто'}
load();
</script></body></html>"""

DRIVER = """<a href="/driver?code={{ code|urlencode }}">← Мой баланс</a><h2>Отправить расход</h2>
<div class="c"><input id="amount" type="number" inputmode="numeric" placeholder="Сумма, ₽"><input id="comment" placeholder="На что потратили"><input id="photo" type="file" accept="image/*"><button id="send">Отправить на проверку</button><p id="msg"></p></div>
{% for x in claims %}<div class="c">{{ x.date }} · <b>{{ x.amount }} ₽</b> · {{ x.comment }}<br>{{ {'pending':'На проверке','approved':'Утверждено','rejected':'Отклонено'}[x.status] }}</div>{% endfor %}
<script>
const $=id=>document.getElementById(id),code={{ code|tojson }};
async function shrink(file){const img=new Image();img.src=URL.createObjectURL(file);await img.decode();
const k=Math.min(1,1280/Math.max(img.width,img.height)),c=document.createElement('canvas');c.width=img.width*k;c.height=img.height*k;
c.getContext('2d').drawImage(img,0,0,c.width,c.height);return new Promise(r=>c.toBlob(r,'image/jpeg',0.7))}
$('send').onclick=async()=>{const f=$('photo').files[0];if(!f){$('msg').textContent='Приложите фото';return}
$('send').disabled=true;$('msg').textContent='Отправляем…';
try{const body=new FormData();body.append('amount',$('amount').value);body.append('comment',$('comment').value);body.append('photo',await shrink(f),'r.jpg');
const me=await(await fetch('/auth/session',{cache:'no-store'})).json();
const d=await(await fetch('/driver-expense?code='+encodeURIComponent(code),{method:'POST',headers:{'X-CSRF-Token':me.csrf_token},body})).json();
if(d.ok){location.reload();return}$('msg').textContent=d.message||'Ошибка. Обновите страницу.'}
catch(e){$('msg').textContent='Нет связи. Обновите страницу и проверьте, появился ли чек.'}
$('send').disabled=false};
</script></body></html>"""
