from test_dashboard_ai import make_app
from test_dashboard_v4 import BASE, fin_dash
from dashboard.local_contract import FILES

def test_local_contract_is_get_only_and_has_isolated_csp(fin_dash):
    app=make_app(fin_dash.engine_url)
    c=app.test_client()
    r=c.get('/contract-local',base_url=BASE)
    assert r.status_code==200
    assert "form-action 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["Referrer-Policy"]=="no-referrer"
    assert r.headers["Cache-Control"]=="no-store"
    assert c.get('/contract-local/photoact',base_url=BASE).status_code==200
    assert c.post('/contract-local/photoact',base_url=BASE,json={}).status_code==405
    assert c.post('/contract-local',base_url=BASE,json={'synthetic':'not accepted'}).status_code==405
    assert c.get('/contract-local?unexpected=1',base_url=BASE).status_code==400
    assert c.get('/contract-local/assets/unknown',base_url=BASE).status_code==404
    for name in FILES:
        assert c.get('/contract-local/assets/'+name,base_url=BASE).status_code==200
    assert c.get('/d/register',base_url=BASE).status_code==503
