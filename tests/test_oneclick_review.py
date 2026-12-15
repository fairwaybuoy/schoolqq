from fastapi.testclient import TestClient

from windows.oneclick.launcher import create_app
from windows.oneclick.workflow import Workflow


def test_results_route_keeps_a_confirmed_choice_on_a_stale_update():
    flow = Workflow(None)
    site = 'http://127.0.0.1:18000'
    app = create_app(flow, 'test-entry', '127.0.0.1:18000', lambda: None)
    browser = TestClient(app, base_url=site, headers={'Origin': site})
    assert browser.get('/assets/browser.js').status_code == 403
    browser.get('/open/test-entry')
    assert browser.get('/assets/browser.js').status_code == 200
    assert browser.get('/assets/launcher.py').status_code == 404
    assert browser.get('/api/results').status_code == 409

    flow.stage = 'results'
    flow.results['notice'] = {
        'section': 'schedule', 'title': '班会', 'groups': ['测试群'],
        'sent': '2026-12-01T08:00:00+08:00', 'dates': [],
    }
    path = '/api/results/notice/decision'
    choice = {'expected': 'pending', 'value': 'confirmed'}
    assert browser.post(path, json=choice).json() == {'decision': 'confirmed'}
    assert browser.post(path, json={'expected': 'pending', 'value': 'dismissed'}).status_code == 409
    assert browser.get('/api/results').json()[0]['decision'] == 'confirmed'
    assert browser.get('/api/status').json()['result_revision'] == 1

    undo = {'expected': 'confirmed', 'value': 'pending'}
    assert browser.post(path, json=undo).json() == {'decision': 'pending'}
    assert browser.get('/api/results').json()[0]['decision'] == 'pending'
    assert browser.post(path, json=undo).status_code == 409
