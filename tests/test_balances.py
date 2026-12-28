import io

from fleetai import create_app
from fleetai.auth import issue_driver_link
from fleetai.db import Session
from fleetai.models import Car, DriverWalletTransaction as Tx


def test_claim_approval_credits_once(tmp_path):
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / '.test-data' / f'{tmp_path.name}.sqlite'
    path.unlink(missing_ok=True)
    app = create_app({'TESTING': True, 'DATABASE_URL': f'sqlite:///{path}'})
    with Session() as s:
        s.add(Car(code='111', driver='Тест'))
        s.commit()
    views = app.view_functions
    photo = (io.BytesIO(b'\xff\xd8\xff123'), 'r.jpg')
    with app.test_request_context('/driver-expense?code=111', method='POST',
                                  data={'amount': '500', 'comment': 'мойка', 'photo': photo}):
        assert views['main.driver_expense']().json['ok']
    for expected in (True, False):
        with app.test_request_context(json={'approve': True}, method='POST'):
            result = app.make_response(views['main.api_balances_review'](1))
            assert result.json['ok'] is expected
    with Session() as s:
        assert [t.amount for t in s.query(Tx).filter(Tx.source == 'expense_claim')] == [500]
    client = app.test_client()
    assert client.get('/api/balances-overview').status_code == 401
    assert client.get('/balance-receipt/1').status_code in (302, 401)
    assert client.get('/balances').status_code == 302


def test_driver_sends_receipt_through_real_protection(secure_app):
    with Session() as s:
        s.add(Car(code='T1', driver='Alice'))
        s.commit()
    with Session() as s:
        raw, _ = issue_driver_link(s, 'T1')
        s.commit()
    base = 'https://localhost'
    driver = secure_app.test_client()
    assert driver.post('/auth/driver/consume', json={'ticket': raw}, base_url=base).status_code == 303

    def send(**extra):
        form = {'amount': '700', 'comment': 'масло', 'photo': (io.BytesIO(b'\xff\xd8\xff1'), 'r.jpg')}
        return driver.post('/driver-expense?code=T1', data=form, base_url=base, **extra)

    assert send().status_code == 403
    token = driver.get('/auth/session', base_url=base).json['csrf_token']
    assert send(headers={'X-CSRF-Token': token}).json == {'ok': True}
    assert driver.get('/driver-expense?code=T1', base_url=base).status_code == 200
    assert driver.get('/api/balances-overview', base_url=base).status_code == 403
    assert driver.get('/balance-receipt/1', base_url=base).status_code == 403


def test_owner_sets_todays_balance_and_rate(secure_app):
    from fleetai.routes import driver_wallet_snapshot
    with Session() as s:
        s.add(Car(code='897', driver='Alice', daily_rent=1800))
        s.commit()
    view = secure_app.view_functions['main.api_balances_set']
    for _ in range(2):  # repeating the same reconciliation changes nothing
        with secure_app.test_request_context(method='POST', json={'code': '897', 'balance': '-4000', 'daily': '2000'}):
            assert view().json['ok']
    with Session() as s:
        car = s.query(Car).filter_by(code='897').one()
        assert car.daily_rent == 2000 and car.weekly_payment == 14000
        assert driver_wallet_snapshot(s, car)['balance'] == -4000
