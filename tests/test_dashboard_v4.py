"""FleetAI 4.0 dashboard: owner-only, read-only, real data mapping."""
import re

import pytest
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash

PASSWORD = 'Synthetic dashboard password 2026!'
BASE = 'https://localhost'


@pytest.fixture
def dash(tmp_path):
    url = 'sqlite:///' + str(tmp_path / 'dash.sqlite')
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("""CREATE TABLE cars (id INTEGER PRIMARY KEY, code TEXT, brand TEXT, model TEXT, plate TEXT,
            year INTEGER, status TEXT, driver TEXT, owner_type TEXT, investor_name TEXT, investor_percent INTEGER,
            weekly_payment INTEGER, daily_rent INTEGER, driver_deposit INTEGER, current_mileage INTEGER)"""))
        c.execute(text("CREATE TABLE auth_owners (id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT)"))
        rows = [
            ('621', 'hyundai', 'solaris', 'т621су716', None, 'Работает', 'Сергей В.', 'investor', 'илья', 75, 0, 1857, 10000, 120000),
            ('686', 'Lada', 'Granta', '686', None, 'Работает', 'Тимур', 'own', 'Марк', 70, 11000, 0, 8000, 0),
            ('636', 'hyundai', 'solaris', 'к636те716', None, 'Ремонт', '', 'investor', 'илья', 75, 0, 1857, 0, 0),
            ('119', 'Kia', 'Rio', 'В119ЕН716', 2018, 'Простой', '', 'own', '', 0, 0, 0, 0, 0),
        ]
        for r in rows:
            c.execute(text("""INSERT INTO cars (code, brand, model, plate, year, status, driver, owner_type, investor_name,
                investor_percent, weekly_payment, daily_rent, driver_deposit, current_mileage)
                VALUES (:a,:b,:c,:d,:e,:f,:g,:h,:i,:j,:k,:l,:m,:n)"""), dict(zip('abcdefghijklmn', r)))
        c.execute(text("INSERT INTO auth_owners VALUES (1, 'owner', :h)"),
                  {'h': generate_password_hash(PASSWORD, method='pbkdf2:sha256:1000')})
    calls = []

    def fake_wialon():
        calls.append(1)
        return ([{'id': 50496, 'name': 'Hyundai А621СУ 716', 'lat': 55.79, 'lon': 49.12, 'speed_kmh': 0, 'course': 0, 'time': 1},
                 {'id': 50484, 'name': 'Kia Х167СО716', 'lat': None, 'lon': None, 'speed_kmh': None, 'course': None, 'time': None}], None)

    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': url,
                      'PUBLIC_URL': BASE, 'WIALON_FETCH': fake_wialon})
    app.calls = calls
    app.engine_url = url
    return app


def login(client, password=PASSWORD, remember=False):
    form = client.get('/login', base_url=BASE).get_data(as_text=True)
    csrf = re.search(r'name="csrf" value="([^"]+)"', form).group(1)
    return client.post('/login', base_url=BASE, headers={'Origin': BASE},
                       data={'username': 'Owner', 'password': password, 'csrf': csrf, **({'remember': '1'} if remember else {})})


def test_requires_login(dash):
    c = dash.test_client()
    assert c.get('/', base_url=BASE).status_code == 302
    assert c.get('/api/v4/fleet', base_url=BASE).status_code == 401
    assert c.get('/api/v4/positions', base_url=BASE).status_code == 401
    assert dash.calls == []


def test_wrong_password_and_foreign_origin_rejected(dash):
    c = dash.test_client()
    assert login(c, 'wrong password').status_code == 401
    form = c.get('/login', base_url=BASE).get_data(as_text=True)
    csrf = re.search(r'name="csrf" value="([^"]+)"', form).group(1)
    r = c.post('/login', base_url=BASE, headers={'Origin': 'https://evil.invalid'},
               data={'username': 'owner', 'password': PASSWORD, 'csrf': csrf})
    assert r.status_code == 403
    assert c.get('/api/v4/fleet', base_url=BASE).status_code == 401


def test_login_rate_limited(dash):
    c = dash.test_client()
    for _ in range(5):
        assert login(c, 'wrong password').status_code == 401
    assert login(c).status_code == 429


def test_owner_sees_real_fleet(dash):
    c = dash.test_client()
    assert login(c).status_code == 303
    page = c.get('/', base_url=BASE)
    assert page.status_code == 200 and b'/api/v4/fleet' in page.data
    data = c.get('/api/v4/fleet', base_url=BASE).get_json()
    cars = {x['code']: x for x in data['cars']}
    assert set(cars) == {'267', '621', '636', '686'}   # 119 hidden (now 665); 267 not in DB yet
    assert cars['267']['status'] == 'nodata' and cars['267']['in_db'] is False and cars['267']['plate'] == 'Х267СО716'
    assert cars['621']['status'] == 'rented' and cars['621']['owner'] == 'ilya'
    assert cars['621']['rate'] == '1 857 ₽/сут' and cars['621']['deposit'] == 1_000_000
    assert cars['636']['status'] == 'repair'
    assert cars['686']['owner'] == 'mark' and 'исправить тип' in cars['686']['flag']
    assert all(x['balance'] is None for x in data['cars'])   # wallet not connected: no invented numbers
    assert sorted(d['name'] for d in data['drivers']) == ['Сергей В.', 'Тимур']


def test_positions_matched_to_cars(dash):
    c = dash.test_client()
    login(c)
    data = c.get('/api/v4/positions', base_url=BASE).get_json()
    units = {u['id']: u for u in data['units']}
    assert units[50496]['car_code'] == '621'
    assert units[50484]['car_code'] == '267'   # Wialon typo Х167СО716 -> 267


def test_dashboard_never_writes(dash):
    before = create_engine(dash.engine_url).connect().execute(text('SELECT count(*) FROM cars')).scalar()
    c = dash.test_client()
    login(c)
    for path in ('/', '/api/v4/fleet', '/api/v4/positions'):
        c.get(path, base_url=BASE)
    after = create_engine(dash.engine_url).connect().execute(text('SELECT count(*) FROM cars')).scalar()
    assert before == after
    import dashboard.data as d
    import inspect
    source = inspect.getsource(d).upper()
    assert not re.search(r'\b(INSERT|UPDATE|DELETE|ALTER|DROP|CREATE)\b', source.replace('CREATE_ENGINE', ''))


def test_wialon_client_refuses_commands():
    from dashboard import wialon
    with pytest.raises(ValueError):
        wialon._call('unit/exec_cmd', {})


def test_logout_needs_csrf(dash):
    c = dash.test_client()
    login(c)
    assert c.post('/logout', base_url=BASE, headers={'Origin': BASE}).status_code == 403
    csrf = c.get('/api/v4/fleet', base_url=BASE).get_json()['csrf']
    assert c.post('/logout', base_url=BASE, headers={'Origin': BASE, 'X-CSRF': csrf}).status_code == 200
    assert c.get('/api/v4/fleet', base_url=BASE).status_code == 401


def test_remembered_owner_session_keeps_secure_cookie_and_expires(dash):
    import time
    c = dash.test_client()
    page = c.get('/login', base_url=BASE).get_data(as_text=True)
    assert 'name="remember" value="1" checked' in page
    result = login(c, remember=True)
    cookie = result.headers['Set-Cookie']
    assert 'Expires=' in cookie and 'Secure' in cookie and 'HttpOnly' in cookie and 'SameSite=Lax' in cookie
    with c.session_transaction(base_url=BASE) as sess:
        assert sess.permanent and sess['remember'] is True
        assert 'password' not in sess
        sess['iat'] = int(time.time()) - 9 * 3600
    assert c.get('/', base_url=BASE).status_code == 200
    with c.session_transaction(base_url=BASE) as sess:
        sess['iat'] = int(time.time()) - 31 * 86400
    assert c.get('/api/v4/fleet', base_url=BASE).status_code == 401


def test_unremembered_session_and_old_cookie_still_expire_after_eight_hours(dash):
    import time
    for legacy in (False, True):
        c = dash.test_client()
        result = login(c)
        assert 'Expires=' not in result.headers['Set-Cookie']
        with c.session_transaction(base_url=BASE) as sess:
            if legacy:
                sess.pop('remember', None)
            sess['iat'] = int(time.time()) - 9 * 3600
        assert c.get('/api/v4/fleet', base_url=BASE).status_code == 401


def test_remembered_session_revoked_on_password_change_and_logout(dash):
    c = dash.test_client()
    login(c, remember=True)
    csrf = c.get('/api/v4/fleet', base_url=BASE).json['csrf']
    assert c.post('/logout', base_url=BASE, headers={'Origin': BASE, 'X-CSRF': csrf}).status_code == 200
    assert c.get('/api/v4/fleet', base_url=BASE).status_code == 401
    login(c, remember=True)
    eng = create_engine(dash.engine_url)
    with eng.begin() as conn:
        conn.execute(text('UPDATE auth_owners SET password_hash=:h WHERE id=1'),
                     {'h': generate_password_hash('new synthetic password', method='pbkdf2:sha256:1000')})
    assert c.get('/api/v4/fleet', base_url=BASE).status_code == 401


def test_security_headers(dash):
    r = dash.test_client().get('/login', base_url=BASE)
    assert "frame-ancestors 'none'" in r.headers['Content-Security-Policy']
    assert r.headers['X-Frame-Options'] == 'DENY'


def test_dashboard_page_script_parses(tmp_path):
    """A syntax error in the single-page script leaves the dashboard blank."""
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which('node')
    if not node:
        pytest.skip('node is not installed')
    html = (Path(__file__).resolve().parents[1] / 'dashboard' / 'static' / 'index.html').read_text(encoding='utf-8')
    script = '\n'.join(re.findall(r'<script>(.*?)</script>', html, re.S))
    assert script.strip()
    js = tmp_path / 'page.js'
    js.write_text(script, encoding='utf-8')
    result = subprocess.run([node, '--check', str(js)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]


def test_267_in_database_is_personal_use(dash):
    eng = create_engine(dash.engine_url)
    with eng.begin() as c:
        c.execute(text("""INSERT INTO cars (code, brand, model, plate, status, driver, owner_type, investor_name,
            investor_percent, weekly_payment, daily_rent, driver_deposit, current_mileage)
            VALUES ('267','Kia','Rio','Х267СО716','Работает','','own','',0,0,0,0,0)"""))
    c = dash.test_client()
    login(c)
    cars = {x['code']: x for x in c.get('/api/v4/fleet', base_url=BASE).get_json()['cars']}
    assert cars['267']['status'] == 'personal' and cars['267'].get('in_db', True) is True
    assert cars['267']['plates'] == ['С665ХК716', 'Х267СО716']


@pytest.fixture
def fin_dash(tmp_path):
    from datetime import datetime
    from fleetai.models import Base
    import fleetai.auth_models  # noqa: F401  (auth tables exist in production)
    url = 'sqlite:///' + str(tmp_path / 'fin.sqlite')
    eng = create_engine(url)
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS auth_owners (id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT)"))
        c.execute(text("INSERT INTO auth_owners VALUES (1, 'owner', :h)"),
                  {'h': generate_password_hash(PASSWORD, method='pbkdf2:sha256:1000')})
        c.execute(text("""INSERT INTO cars (id, code, brand, model, plate, status, driver, owner_type, investor_name,
            investor_percent, settlement_day) VALUES
            (1,'621','Hyundai','Solaris','Т621СУ716','Работает','Сергей','investor','илья',75,15),
            (2,'897','Kia','Rio','К897УР716','Работает','Иван','own','',0,15)"""))
        now = datetime.now()
        c.execute(text("INSERT INTO operations (id, date, car_code, type, category, description, amount) VALUES "
                       "(1, :d, '621', 'income', 'Аренда', 'оплата', 13000), (2, :d, '621', 'repair', 'Ремонт', 'колодки', 2000)"),
                  {'d': now})
        c.execute(text("INSERT INTO income (operation_id, car_code, date, amount, income_type) VALUES (1, '621', :d, 13000, 'rent')"), {'d': now})
        c.execute(text("INSERT INTO expenses (operation_id, car_code, date, category, amount, share_type) VALUES (2, '621', :d, 'Ремонт', 2000, 'shared')"), {'d': now})
    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': url, 'PUBLIC_URL': BASE,
                      'WIALON_FETCH': lambda: ([], None)})
    app.engine_url = url
    return app


def test_finance_matches_old_fleetai_calculation(fin_dash):
    from sqlalchemy.orm import Session
    from fleetai.finance import calculate_period_for_car, period_bounds_for_car
    from fleetai.models import Car
    c = fin_dash.test_client()
    assert c.get('/api/v4/finance', base_url=BASE).status_code == 401
    login(c)
    data = c.get('/api/v4/finance', base_url=BASE).get_json()
    row = {x['code']: x for x in data['cars']}['621']
    with Session(create_engine(fin_dash.engine_url)) as s:
        car = s.query(Car).filter_by(code='621').one()
        calc = calculate_period_for_car(s, car, *period_bounds_for_car(car))
    assert row['income'] == calc['income'] * 100 == 1_300_000
    assert row['expenses'] == calc['expenses'] * 100 == 200_000
    assert row['investor_amount'] == calc['investor_amount'] * 100
    assert row['period_share'] == 825_000 and row['period_due'] == 825_000   # (13000-2000)*75%, this period only
    assert row['gps'] == 50_000 and row['garage'] in (150_000,) and row['recurring_booked'] is False


def test_journal_and_repairs(fin_dash):
    c = fin_dash.test_client()
    login(c)
    ops = c.get('/api/v4/journal?days=30', base_url=BASE).get_json()['operations']
    assert [(o['label'], o['dir'], o['amount']) for o in ops][:2] in (
        [('Доход', 'in', 1_300_000), ('Ремонт', 'out', 200_000)], [('Ремонт', 'out', 200_000), ('Доход', 'in', 1_300_000)])
    rep = c.get('/api/v4/repairs', base_url=BASE).get_json()
    assert rep['expenses'][0]['amount'] == 200_000 and rep['expenses'][0]['description'] == 'колодки'


def test_finance_module_has_no_write_sql():
    import inspect
    import dashboard.finance as f
    import dashboard.rent as r
    src = (inspect.getsource(f) + inspect.getsource(r)).upper()
    assert not re.search(r'\b(INSERT|UPDATE|DELETE|ALTER|DROP|CREATE TABLE|COMMIT)\b', src)


def test_rent_uses_old_fleetai_calculation(fin_dash):
    from datetime import datetime
    eng = create_engine(fin_dash.engine_url)
    with eng.begin() as c:
        # SQLite lower() is ASCII-only (PostgreSQL is not), so the test driver name is Latin.
        c.execute(text("UPDATE cars SET daily_rent = 1857, driver_deposit = 10000, driver = 'Sergey' WHERE code = '621'"))
        c.execute(text("INSERT INTO driver_wallet_transactions (driver_name, car_code, amount, transaction_type, source, date) "
                       "VALUES ('Sergey', '621', 5000, 'topup', 'manual', :d)"), {'d': datetime.now()})
        c.execute(text("INSERT INTO driver_debts (driver_name, car_code, original_amount, paid_amount, balance, status, reason, created_at) "
                       "VALUES ('Sergey', '621', 3000, 0, 3000, 'open', 'штраф', :d)"), {'d': datetime.now()})
    c = fin_dash.test_client()
    assert c.get('/api/v4/rent', base_url=BASE).status_code == 401
    login(c)
    rows = {r['code']: r for r in c.get('/api/v4/rent', base_url=BASE).get_json()['rentals']}
    assert set(rows) == {'621', '897'}
    r = rows['621']
    assert r['wallet'] == 500_000 and r['deposit'] == 1_000_000 and r['debt_total'] == 300_000
    assert r['daily_rent'] == 185_700 and r['debts'][0]['reason'] == 'штраф'


def test_rent_hides_former_debts_without_changing_ledger(fin_dash):
    from datetime import datetime
    eng = create_engine(fin_dash.engine_url)
    with eng.begin() as conn:
        conn.execute(text("UPDATE cars SET driver = 'Иван' WHERE code = '621'"))
        conn.execute(text("UPDATE cars SET driver = '' WHERE code = '897'"))
        conn.execute(text("INSERT INTO driver_wallet_transactions (driver_name, car_code, amount, transaction_type, source, date) "
                          "VALUES ('Иван', '621', -1500, 'daily_rent', 'manual', :d)"), {'d': datetime.now()})
        conn.execute(text("INSERT INTO driver_debts (driver_name, car_code, original_amount, paid_amount, balance, status, reason, created_at) "
                          "VALUES (' иВАН ', '621', 3000, 0, 3000, 'open', 'штраф', :d), "
                          "('Бывший', '621', 7000, 0, 7000, 'open', 'старый долг', :d), "
                          "('Другой', '897', 4000, 0, 4000, 'open', 'старый долг', :d)"), {'d': datetime.now()})
    client = fin_dash.test_client()
    login(client)
    rows = {r['code']: r for r in client.get('/api/v4/rent', base_url=BASE).get_json()['rentals']}
    assert rows['621']['wallet'] == -150_000
    assert rows['621']['debt_total'] == 300_000
    assert [d['reason'] for d in rows['621']['debts']] == ['штраф']
    assert rows['897']['debt_total'] == 0 and not rows['897']['debts']
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*), SUM(balance) FROM driver_debts")).one() == (3, 14000)


def test_contracts_hide_personal_data(fin_dash):
    eng = create_engine(fin_dash.engine_url)
    with eng.begin() as c:
        c.execute(text("""CREATE TABLE driver_contracts (id TEXT PRIMARY KEY, public_token TEXT, car_code TEXT, status TEXT,
            driver_name TEXT, passport_number TEXT, phone TEXT, daily_rent INTEGER, deposit INTEGER, rental_start_date TEXT,
            signed_at TIMESTAMP, created_at TIMESTAMP, updated_at TIMESTAMP, pdf_data BLOB)"""))
        c.execute(text("INSERT INTO driver_contracts VALUES ('c1','tok','621','signed','Сергей','123456','+79990000000',1857,10000,'01.11.2026',NULL,'2026-11-01','2026-11-01',NULL)"))
    c = fin_dash.test_client()
    login(c)
    resp = c.get('/api/v4/contracts', base_url=BASE)
    body = resp.get_data(as_text=True)
    assert resp.get_json()['contracts'][0]['driver'] == 'Сергей'
    assert '123456' not in body and '7999' not in body and 'tok' not in body


@pytest.fixture
def ops_dash(fin_dash):
    saved = []

    def fake_save(parsed):
        saved.append(parsed)
        return {'ok': True, 'message': f"Сохранено: {parsed['car_code']} {parsed['type']}"}

    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': fin_dash.engine_url,
                      'PUBLIC_URL': BASE, 'WIALON_FETCH': lambda: ([], None), 'OPS_SAVE': fake_save})
    app.saved = saved
    return app


def csrf_headers(c):
    return {'Origin': BASE, 'X-CSRF': c.get('/api/v4/fleet', base_url=BASE).get_json()['csrf']}


def test_ops_need_login_csrf_and_origin(ops_dash):
    c = ops_dash.test_client()
    assert c.post('/api/v4/ops/preview', base_url=BASE, json={'message': '621 получил 13000'}).status_code == 401
    login(c)
    assert c.post('/api/v4/ops/preview', base_url=BASE, json={'message': '621 получил 13000'},
                  headers={'Origin': BASE}).status_code == 403
    h = csrf_headers(c)
    assert c.post('/api/v4/ops/preview', base_url=BASE, json={'message': '621 получил 13000'},
                  headers={'Origin': 'https://evil.invalid', 'X-CSRF': h['X-CSRF']}).status_code == 403
    assert ops_dash.saved == []


def test_ops_preview_then_commit_once(ops_dash):
    c = ops_dash.test_client()
    login(c)
    h = csrf_headers(c)
    pv = c.post('/api/v4/ops/preview', base_url=BASE, json={'message': '621 получил 13000'}, headers=h).get_json()
    assert pv['ok'] and pv['items'][0]['type'] == 'income' and pv['items'][0]['amount'] == 1_300_000
    assert ops_dash.saved == []                       # preview never saves
    body = {'message': '621 получил 13000', 'fingerprint': pv['fingerprint'], 'key': 'k' * 20}
    r1 = c.post('/api/v4/ops/commit', base_url=BASE, json=body, headers=h)
    r2 = c.post('/api/v4/ops/commit', base_url=BASE, json=body, headers=h)
    assert r1.status_code == 200 and r2.status_code == 200
    assert len(ops_dash.saved) == 1                   # double click does not double-save
    changed = dict(body, message='621 получил 99000')
    assert c.post('/api/v4/ops/commit', base_url=BASE, json=changed, headers=h).status_code == 409


def test_ops_reject_unknown_retired_and_missing_cars(ops_dash):
    c = ops_dash.test_client()
    login(c)
    h = csrf_headers(c)
    for msg, needle in (('просто текст', 'Не понял'), ('119 получил 1000', 'ездит как 665'),
                        ('777 получил 1000', 'нет в базе')):
        pv = c.post('/api/v4/ops/preview', base_url=BASE, json={'message': msg}, headers=h).get_json()
        assert not pv['ok'] and needle in pv['items'][0]['problem'], msg
        r = c.post('/api/v4/ops/commit', base_url=BASE, headers=h,
                   json={'message': msg, 'fingerprint': pv['fingerprint'], 'key': 'z' * 20 + msg[:3]})
        assert r.status_code == 400
    assert ops_dash.saved == []


def test_ops_real_save_operation_writes_like_old_fleetai(fin_dash):
    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': fin_dash.engine_url,
                      'PUBLIC_URL': BASE, 'WIALON_FETCH': lambda: ([], None)})
    c = app.test_client()
    login(c)
    h = csrf_headers(c)
    pv = c.post('/api/v4/ops/preview', base_url=BASE, json={'message': '897 получил 12000'}, headers=h).get_json()
    r = c.post('/api/v4/ops/commit', base_url=BASE, headers=h,
               json={'message': '897 получил 12000', 'fingerprint': pv['fingerprint'], 'key': 'real-save-key-0001'})
    assert r.status_code == 200, r.get_json()
    eng = create_engine(fin_dash.engine_url)
    with eng.connect() as conn:
        op = conn.execute(text("SELECT type, amount FROM operations WHERE car_code = '897'")).one()
        inc = conn.execute(text("SELECT amount FROM income WHERE car_code = '897'")).scalar()
    assert tuple(op) == ('income', 12000) and inc == 12000


def act(c, h, name, data, key):
    return c.post('/api/v4/act/' + name, base_url=BASE, headers=h, json={'key': key, 'data': data})


def test_actions_use_old_fleetai_handlers(fin_dash):
    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': fin_dash.engine_url,
                      'PUBLIC_URL': BASE, 'WIALON_FETCH': lambda: ([], None)})
    c = app.test_client()
    assert act(c, {}, 'topup', {'car_code': '621', 'amount': 5000}, 'k' * 20).status_code == 401
    login(c)
    h = csrf_headers(c)
    assert act(c, {'Origin': BASE}, 'topup', {'car_code': '621', 'amount': 5000}, 'k' * 20).status_code == 403
    r = act(c, h, 'topup', {'car_code': '621', 'amount': 5000, 'payment_method': 'cash', 'comment': 'тест'}, 'topup-key-000001')
    assert r.status_code == 200 and r.get_json()['ok'], r.get_json()
    again = act(c, h, 'topup', {'car_code': '621', 'amount': 5000, 'payment_method': 'cash'}, 'topup-key-000001')
    assert 'повторное' in again.get_json()['message']
    r = act(c, h, 'fine', {'car_code': '621', 'amount': 1000, 'reason': 'превышение'}, 'fine-key-0000001')
    assert r.status_code == 200 and r.get_json()['ok'], r.get_json()
    r = act(c, h, 'add_car', {'code': '777', 'brand': 'Kia', 'model': 'Rio', 'plate': 'А777АА716'}, 'addcar-key-00001')
    assert r.status_code == 200 and r.get_json()['ok'], r.get_json()
    assert act(c, h, 'topup', {'car_code': '119', 'amount': 100}, 'retired-key-0001').status_code == 400
    assert act(c, h, 'drop_table', {}, 'unknown-key-0001').status_code == 404
    eng = create_engine(fin_dash.engine_url)
    with eng.connect() as conn:
        wallet = conn.execute(text("SELECT sum(amount) FROM driver_wallet_transactions WHERE car_code = '621'")).scalar()
        cars = conn.execute(text("SELECT count(*) FROM cars WHERE code = '777'")).scalar()
    assert wallet == 5000 - 1000 and cars == 1


def test_assign_driver_through_old_handler(fin_dash):
    from datetime import date
    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': fin_dash.engine_url,
                      'PUBLIC_URL': BASE, 'WIALON_FETCH': lambda: ([], None)})
    c = app.test_client()
    login(c)
    h = csrf_headers(c)
    r = act(c, h, 'assign', {'car_code': '897', 'driver': 'Petr', 'start_date': date.today().isoformat(),
                             'daily_rent': 1857, 'opening_balance': 0}, 'assign-key-00001')
    assert r.status_code == 200 and r.get_json()['ok'], r.get_json()
    with create_engine(fin_dash.engine_url).connect() as conn:
        assert conn.execute(text("SELECT driver FROM cars WHERE code = '897'")).scalar() == 'Petr'


def test_preview_marks_income_from_driver(ops_dash):
    c = ops_dash.test_client()
    login(c)
    h = csrf_headers(c)
    eng = create_engine(ops_dash.config['DATABASE_URL'])
    with eng.begin() as conn:
        conn.execute(text("UPDATE cars SET driver = '' WHERE code = '897'"))
    pv = c.post('/api/v4/ops/preview', base_url=BASE, headers=h,
                json={'message': '621 получил 13000 / 897 получил 5000 / 621 мойка 500'}).get_json()
    drivers = [i['driver'] for i in pv['items']]
    assert drivers == ['Сергей', '', '']     # only income on a car with a driver


def op_change(c, h, op_id, what, data, key):
    return c.post(f'/api/v4/op/{op_id}/{what}', base_url=BASE, headers=h, json={'key': key, 'data': data})


def test_edit_and_delete_operations(fin_dash):
    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': fin_dash.engine_url,
                      'PUBLIC_URL': BASE, 'WIALON_FETCH': lambda: ([], None)})
    c = app.test_client()
    assert op_change(c, {}, 2, 'delete', {}, 'del-key-00000001').status_code == 401
    login(c)
    h = csrf_headers(c)
    eng = create_engine(fin_dash.engine_url)
    q = lambda sql: eng.connect().execute(text(sql)).scalar()
    # repair edited in place (same operation id)
    r = op_change(c, h, 2, 'edit', {'message': '621 ремонт колодки 3000'}, 'edit-key-0000001')
    assert r.status_code == 200, r.get_json()
    assert q("SELECT amount FROM expenses WHERE operation_id = 2") == 3000
    # income replaced: new record saved, old one removed
    r = op_change(c, h, 1, 'edit', {'message': '621 получил 14000'}, 'edit-key-0000002')
    assert r.status_code == 200, r.get_json()
    assert q("SELECT count(*) FROM operations WHERE id = 1") == 0
    assert q("SELECT sum(amount) FROM income WHERE car_code = '621'") == 14000
    # driver top-up deleted: income and wallet both go back
    act(c, h, 'topup', {'car_code': '621', 'amount': 5000, 'payment_method': 'cash'}, 'topup-for-delete1')
    top_id = q("SELECT id FROM operations WHERE raw_message LIKE '%DRIVER_TOPUP%'")
    assert q("SELECT sum(amount) FROM driver_wallet_transactions WHERE car_code = '621'") == 5000
    r = op_change(c, h, top_id, 'delete', {}, 'del-key-00000002')
    assert r.status_code == 200, r.get_json()
    assert q("SELECT sum(amount) FROM driver_wallet_transactions WHERE car_code = '621'") == 0
    assert q(f"SELECT count(*) FROM income WHERE operation_id = {top_id}") == 0
    assert op_change(c, h, 99999, 'delete', {}, 'del-key-00000003').status_code == 404


def test_driver_board_cards(fin_dash):
    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': fin_dash.engine_url,
                      'PUBLIC_URL': BASE, 'WIALON_FETCH': lambda: ([], None)})
    c = app.test_client()
    assert c.post('/api/v4/board', base_url=BASE, json={'data': {'name': 'Иван'}}).status_code == 401
    login(c)
    h = csrf_headers(c)
    assert c.get('/api/v4/board', base_url=BASE).get_json()['cards'] == []
    r = c.post('/api/v4/board', base_url=BASE, headers=h, json={'data': {'name': 'Иван', 'phone': '+7900', 'car_code': '897'}})
    card_id = r.get_json()['id']
    assert r.status_code == 200
    assert c.post(f'/api/v4/board/{card_id}', base_url=BASE, headers=h, json={'data': {'stage': 'contract'}}).status_code == 200
    assert c.post(f'/api/v4/board/{card_id}', base_url=BASE, headers=h, json={'data': {'stage': 'rent'}}).status_code == 400
    assert c.post('/api/v4/board', base_url=BASE, headers=h, json={'data': {'name': ''}}).status_code == 400
    cards = c.get('/api/v4/board', base_url=BASE).get_json()['cards']
    assert [(x['name'], x['stage'], x['car_code']) for x in cards] == [('Иван', 'contract', '897')]
    assert c.post(f'/api/v4/board/{card_id}/delete', base_url=BASE, headers=h, json={}).status_code == 200
    assert c.get('/api/v4/board', base_url=BASE).get_json()['cards'] == []
    with create_engine(fin_dash.engine_url).connect() as conn:   # old tables untouched
        assert conn.execute(text("SELECT count(*) FROM cars")).scalar() == 2


def test_odometer_units_are_detected():
    from dashboard.service import to_km, is_oil_change
    assert to_km(152_000.0, 150_000) == 152_000            # km
    assert to_km(152_000_000.0, 150_000) == 152_000        # metres
    assert to_km(None, 1) is None
    assert is_oil_change('621 замена масла 2500 фильтр 500')
    assert is_oil_change('Моторное масло')
    assert not is_oil_change('621 масло кпп 3000')
    assert not is_oil_change('датчик давления масла')


def test_service_overview_oil_reminders(fin_dash):
    from datetime import datetime, timedelta
    eng = create_engine(fin_dash.engine_url)
    with eng.begin() as c:
        c.execute(text("UPDATE cars SET current_mileage = 150000 WHERE code IN ('621','897')"))
        c.execute(text("INSERT INTO operations (id, date, car_code, type, category, description, amount, raw_message, mileage) "
                       "VALUES (10, :d, '621', 'service', 'ТО', 'замена масла', 2500, '621 замена масла 2500', NULL), "
                       "(11, :d, '897', 'service', 'ТО', 'замена масла', 2500, '897 замена масла 2500', NULL)"),
                  {'d': datetime.now() - timedelta(days=60)})
        c.execute(text("INSERT INTO mileage (car_code, date, mileage, source) VALUES ('897', :d1, 140000, 'пробег'), ('897', :d2, 151000, 'пробег')"),
                  {'d1': datetime.now() - timedelta(days=61), 'd2': datetime.now() - timedelta(days=1)})

    def fake_odo(moments):
        assert set(moments) == {50496} and set(moments[50496]) == {'day', 'month', 'oil'}
        return {50496: {'name': 'Hyundai А621СУ 716', 'counter_km': None, 'param_now': 152_000_000.0,
                        'at': {'day': 151_800_000.0, 'month': 150_000_000.0, 'oil': 137_500_000.0}}}, None

    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': fin_dash.engine_url, 'PUBLIC_URL': BASE,
                      'WIALON_FETCH': lambda: ([{'id': 50496, 'name': 'Hyundai А621СУ 716', 'lat': 1, 'lon': 1,
                                                 'speed_kmh': 0, 'course': 0, 'time': 1}], None),
                      'ODO_FETCH': fake_odo})
    c = app.test_client()
    assert c.get('/api/v4/service', base_url=BASE).status_code == 401
    login(c)
    data = c.get('/api/v4/service', base_url=BASE).get_json()
    cars = {x['code']: x for x in data['cars']}
    assert cars['621']['odometer_km'] == 152_000 and cars['621']['source'] == 'tracker'
    assert cars['621']['today_km'] == 200
    assert cars['621']['oil']['since_km'] == 14_500 and cars['621']['oil']['status'] == 'soon'
    assert cars['897']['source'] == 'fleetai' and cars['897']['oil']['since_km'] == 11_000
    assert [t['car'] for t in data['tasks']] == ['621'] and 'через 500 км' in data['tasks'][0]['title']


def test_implausible_distance_and_counter_trackers(fin_dash):
    from dashboard.service import _distance
    assert _distance(218_104, 210_104, 16) == 8_000           # 500 km a day: plausible
    assert _distance(218_104, 201_916, 16) is None             # ~1 000 km a day for 16 days: bad reading
    assert _distance(218_104, 201_916, 1) is None              # in one day: impossible
    assert _distance(100, 200, 5) is None                      # odometer went back
    eng = create_engine(fin_dash.engine_url)
    with eng.begin() as conn:
        conn.execute(text("UPDATE cars SET current_mileage = 240000 WHERE code = '621'"))

    def counter_only(moments):
        return {50496: {'name': 'Hyundai А621СУ 716', 'counter_km': 115_074, 'param_now': None, 'at': {}}}, None
    from dashboard.app import create_app
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATABASE_URL': fin_dash.engine_url, 'PUBLIC_URL': BASE,
                      'WIALON_FETCH': lambda: ([{'id': 50496, 'name': 'Hyundai А621СУ 716', 'lat': 1, 'lon': 1,
                                                 'speed_kmh': 0, 'course': 0, 'time': 1}], None),
                      'ODO_FETCH': counter_only})
    c = app.test_client()
    login(c)
    car = {x['code']: x for x in c.get('/api/v4/service', base_url=BASE).get_json()['cars']}['621']
    # the Wialon counter is not the real odometer: the FleetAI value is shown, nothing is mixed
    assert car['odometer_km'] == 240_000 and car['tracker'] == 'counter' and car['source'] == 'fleetai'
    with eng.connect() as conn:   # the reading was recorded for future day/month distances
        assert conn.execute(text("SELECT count(*) FROM dashboard_odometer_log WHERE car_code = '621'")).scalar() == 1


def test_wialon_batch_only_reads():
    from dashboard import wialon
    with pytest.raises(ValueError):
        wialon._call('core/batch', {'params': [{'svc': 'unit/exec_cmd', 'params': {}}]})


def test_repairs_period_is_limited_to_known_values(fin_dash):
    c = fin_dash.test_client()
    login(c)
    assert c.get('/api/v4/repairs?days=3650', base_url=BASE).get_json()['days'] == 3650
    assert c.get('/api/v4/repairs?days=365', base_url=BASE).get_json()['days'] == 365
    assert c.get('/api/v4/repairs?days=99999', base_url=BASE).get_json()['days'] == 180
