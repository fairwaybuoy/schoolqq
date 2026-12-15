import time

from fastapi.testclient import TestClient

from windows.oneclick.phone_link import PhoneLink, create_phone_app
from windows.oneclick.workflow import Workflow


def test_mobile_pairing_and_review_share_desktop_state():
    flow = Workflow(None)
    link = PhoneLink(flow)
    link.code = 'a' * 43
    link.expires = time.monotonic() + 300
    origin = 'http://192.168.123.9:8765'
    app = create_phone_app(link, '192.168.123.9:8765')
    phone = TestClient(app, base_url=origin, headers={'Origin': origin})

    assert phone.get('/').status_code == 200
    assert phone.get('/api/notices').status_code == 401
    assert phone.post('/api/pair', json={'code': link.code},
                      headers={'Origin': 'http://unrelated.test'}).status_code == 403
    invite = link.code
    paired = phone.post('/api/pair', json={'code': invite})
    assert paired.status_code == 200
    assert 'HttpOnly' in paired.headers['set-cookie']
    assert phone.post('/api/pair', json={'code': invite}).status_code == 401
    assert phone.get('/api/qr.png').status_code == 404
    assert phone.post('/api/stop', json={}).status_code == 404

    assert phone.get('/api/notices').json() == {'stage':'starting', 'revision':0, 'items':None}
    flow.stage = 'results'
    flow.results['sample'] = {'groups':['测试群'], 'sent':'2026-12-10T08:00:00+08:00'}
    assert phone.get('/api/notices').json()['items'][0]['decision'] == 'pending'
    assert phone.get('/api/notices?revision=0').json()['items'] is None
    result = phone.post('/api/notices/sample/decision', json={'expected':'pending','value':'confirmed'})
    assert result.json() == {'decision':'confirmed'}
    assert flow.review_results()[0]['decision'] == 'confirmed'
    assert phone.get('/api/notices?revision=0').json()['revision'] == 1

    link.stop()
    assert phone.get('/api/notices').status_code == 401


def test_expired_phone_code_cannot_be_used():
    link = PhoneLink(Workflow(None))
    link.code = 'a' * 43
    origin = 'http://192.168.123.9:8765'
    phone = TestClient(create_phone_app(link, '192.168.123.9:8765'),
                       base_url=origin, headers={'Origin': origin})
    assert phone.post('/api/pair', json={'code': link.code}).status_code == 401
