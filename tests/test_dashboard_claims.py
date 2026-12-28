"""Setting the real balance, and a receipt from the driver's cabinet to the owner's approval."""
import io

from sqlalchemy import text

from test_dashboard_cabinet import ORIGIN, link, setup
from test_dashboard_v4 import BASE, csrf_headers, fin_dash  # noqa: F401  (fixture)


def total(eng):
    with eng.connect() as c:
        return c.execute(text("SELECT SUM(amount) FROM driver_wallet_transactions WHERE car_code='621'")).scalar()


def test_set_balance_and_approve_receipt(fin_dash):
    app, eng, owner = setup(fin_dash)
    with eng.connect() as c:
        books = c.execute(text("SELECT COUNT(*) FROM operations")).scalar()
    r = owner.post('/api/v4/rent/set', base_url=BASE, headers=csrf_headers(owner),
                   json={'data': {'code': '621', 'balance': '-4000', 'daily': '2000'}})
    assert r.get_json()['ok'], r.get_json()
    assert total(eng) == -4000

    driver = app.test_client()
    driver.post('/d/login', base_url=BASE, headers=ORIGIN, json={'ticket': link(owner)})
    csrf = driver.get('/api/d/me', base_url=BASE).get_json()['csrf']

    def send(headers):
        form = {'amount': '700', 'comment': 'масло', 'photo': (io.BytesIO(b'\xff\xd8\xff1'), 'r.jpg')}
        return driver.post('/api/d/expense', base_url=BASE, headers=headers, data=form)

    assert send(ORIGIN).status_code == 403
    assert send(dict(ORIGIN, **{'X-CSRF': csrf})).get_json()['ok']
    assert total(eng) == -4000                                   # nothing before approval
    assert driver.get('/api/v4/rent/claims', base_url=BASE).status_code == 401
    cid = owner.get('/api/v4/rent/claims', base_url=BASE).get_json()['claims'][0]['id']
    assert owner.get(f'/api/v4/rent/claims/{cid}/photo', base_url=BASE).data.startswith(b'\xff\xd8')
    for expected in (200, 409):
        r = owner.post(f'/api/v4/rent/claims/{cid}', base_url=BASE, headers=csrf_headers(owner),
                       json={'data': {'approve': True}})
        assert r.status_code == expected
    assert total(eng) == -3300
    with eng.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM operations")).scalar() == books   # finances untouched
