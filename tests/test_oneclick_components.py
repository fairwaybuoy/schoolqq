import io
import json
import zipfile
from unittest.mock import Mock

from fastapi.testclient import TestClient

from windows.oneclick import launcher
from windows.oneclick.components import COMPONENT_POLICY, ComponentStore, add_component_routes


def package(key, extra=False):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:
        archive.writestr('manifest.json',json.dumps({'id':key,'name':'测试组件','version':'1.0.0','api':1}))
        archive.writestr('index.html','<p>Example</p>')
        if extra:
            archive.writestr('../escape','not allowed')
    return stream.getvalue()


def test_local_component_lifecycle_and_data_isolation(tmp_path):
    address = '127.0.0.1:18000'
    site = 'http://'+address
    app = launcher.create_app(Mock(), 'test-entry', address, lambda: None)
    store = ComponentStore(tmp_path/'components.sqlite3',tmp_path/'unbundled')
    add_component_routes(app,store)
    browser = TestClient(app,base_url=site)
    assert browser.get('/api/components').status_code == 403
    browser.get('/open/test-entry')
    path = '/api/components'
    assert browser.post(path+'/import',content=package('timer-test')).status_code == 403
    browser.headers['Origin'] = site
    assert browser.post(path+'/import',content=package('timer-test',extra=True)).status_code == 422
    assert browser.post(path+'/import',content=package('qq-notices')).status_code == 422
    for name in ('timer-test','other-test'):
        assert browser.post(path+'/import',content=package(name)).status_code == 201
    assert browser.post(path+'/import',content=package('timer-test')).status_code == 409
    assert browser.get('/components/timer-test').headers['Content-Security-Policy'] == COMPONENT_POLICY
    assert browser.post(path+'/timer-test/state',json={'minutes':25}).status_code == 200
    assert browser.get(path+'/other-test/state').json() is None
    assert browser.post(path+'/timer-test/enabled',json={'enabled':False}).status_code == 200
    assert browser.get('/components/timer-test').status_code == 404
    assert browser.post(path+'/timer-test/enabled',json={'enabled':True}).status_code == 200
    assert browser.get(path+'/timer-test/state').json() == {'minutes':25}
    assert browser.post(path+'/timer-test/remove',json={}).status_code == 200
    assert browser.post(path+'/import',content=package('timer-test')).status_code == 201
    assert browser.get(path+'/timer-test/state').json() is None
