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


def test_receipt_alert_push_rejection_and_photo_permissions(fin_dash):
    from datetime import datetime, timedelta
    from base64 import b64decode
    from dashboard import owner_push, fines
    from test_dashboard_owner_push import CONFIG, SUB
    app, eng, owner = setup(fin_dash, **CONFIG)
    assert owner.post("/api/v4/owner-push", base_url=BASE, headers=csrf_headers(owner), json=SUB).status_code == 200
    driver = app.test_client()
    assert driver.post('/d/login', base_url=BASE, headers=ORIGIN, json={'ticket': link(owner)}).status_code == 200
    h = dict(ORIGIN, **{'X-CSRF': driver.get('/api/d/me', base_url=BASE).json['csrf']})
    before = total(eng)
    photo = b64decode("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAwAGADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD3DV9ZstDsnvL9p0t41Z3eK3klCKoyS2xTgADqaqL4p0x7v7Kq6gZ9iyGP+zbnKqzMqlv3fyglG646VJ4qsrjUvCGtWNpH5lzc2E8MSbgNztGwUZPA5I61k39nqsXjafULaHUzaS2VrFusmtdrMkk7MriY7gMSLyuOp7igDWPiXSxdSWwmmeVC6/JbSsHZPvqhC4dhg5VSSMHjg02z8Tabf2s9zbC+kigZkc/2fcA7lcowAKZYhgQQM4wc1lWGm6lb+JVlgsp7O1NzPJdg3CSW0ysG2vGpJdJCxUtgKOX65BN/SbfUNK8O3wFp5l4Lu+nhg8xR5m+4lkj+bOBkMvXpnmgB3/CXaN9macz3AVZWhKNZzCQMqhm+TZuwARlsYHrVk+IdKF/FZC7DSy7NhVGZMsCVBcDaCQMgE5PGOtYraPfaK+k3Vpatqctva3MNwqOiNJLM0cjS/OQMF4znnPz8A4rN07wxqum2cGjGDzomudPuXvlkXagt44FZSCd2SbfjAI/eckYoA7+iiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKAP/2Q==")
    def submit():
        r=driver.post('/api/d/expense',base_url=BASE,headers=h,data={
            'amount':'700','comment':'Synthetic receipt','photo':(io.BytesIO(photo),'receipt.jpg')})
        assert r.json['ok']
    submit()
    assert total(eng) == before
    claim=owner.get('/api/v4/rent/claims',base_url=BASE).json['claims'][0]
    cid=claim['id']
    photo_url=f'/api/v4/rent/claims/{cid}/photo'
    assert app.test_client().get(photo_url,base_url=BASE).status_code==401
    assert driver.get(photo_url,base_url=BASE).status_code==401
    r=owner.get(photo_url,base_url=BASE)
    assert r.data==photo and 'no-store' in r.headers['Cache-Control']
    def load(): return owner.get('/api/v4/alerts',base_url=BASE).json
    row=next(a for a in load()['alerts'] if a['id']==f'expense:{cid}')
    assert row['href']=='#rent' and 'Synthetic receipt' not in str(row)
    sent=[]
    now=datetime.now(fines.MSK).replace(hour=8,minute=0,second=0,microsecond=0)+timedelta(days=1)
    def run(dt):
        return owner_push.notify_due(app,eng,eng,load,now=dt,sender=lambda _a,_s,*,kind:sent.append(kind))
    assert run(now)==1
    assert sent==['owner_expense']
    assert run(now+timedelta(minutes=6))==0
    review=f'/api/v4/rent/claims/{cid}'
    assert owner.post(review,base_url=BASE,headers=csrf_headers(owner),json={'data':{'approve':'false'}}).status_code==400
    assert owner.post(review,base_url=BASE,headers=csrf_headers(owner),json={'data':{'approve':False}}).json['ok']
    assert total(eng)==before
    assert driver.get('/api/d/expense',base_url=BASE).json['claims'][0]['status']=='rejected'
    assert not owner.get('/api/v4/rent/claims',base_url=BASE).json['claims']
    assert not any(a['id']==f'expense:{cid}' for a in load()['alerts'])
    assert run(now+timedelta(minutes=12))==0
    submit()
    assert run(now+timedelta(minutes=18))==1
    assert sent==['owner_expense','owner_expense']
    assert total(eng)==before
