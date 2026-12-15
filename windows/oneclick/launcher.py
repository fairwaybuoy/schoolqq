"""Start the Windows app and serve its local browser interface."""
import asyncio
import hmac
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator

HERE = Path(__file__).resolve().parent
ASSISTANT = HERE.parents[1]
sys.path.insert(0, str(ASSISTANT))

from windows.oneclick.components import ComponentStore, add_component_routes
from windows.oneclick.napcat import NapCat
from windows.oneclick.phone_link import PhoneLink, add_phone_controls
from windows.oneclick.runtime_setup import prepare_runtime
from windows.oneclick.workflow import Decision, Workflow

class Selection(BaseModel):
    group_ids: list[str]
    sent_from: date | None = None
    sent_to: date | None = None

    @field_validator('sent_from','sent_to', mode='before')
    @classmethod
    def calendar_date(cls, value):
        if value is not None and not (isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value)):
            raise ValueError('请选择有效日期。')
        return value


def create_app(flow, server_token, address, shutdown):
    # Browsers share cookies across ports. Each local window owns its own login.
    cookie_name = 'competition_session_' + address.rsplit(':', 1)[1]
    @asynccontextmanager
    async def lifespan(_):
        thread = threading.Thread(target=flow.run, daemon=True)
        thread.start()
        try:
            yield
        finally:
            flow.stop.set()
            await asyncio.to_thread(thread.join, 3)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware('http')
    async def protect(request, call_next):
        if request.headers.get('host') != address:
            return Response(status_code=400)
        path = request.url.path
        if not path.startswith('/open/') and not hmac.compare_digest(
            request.cookies.get(cookie_name, ''), server_token
        ):
            return Response('请从启动程序打开页面。', status_code=403, media_type='text/plain')
        if request.method == 'POST' and request.headers.get('origin') != 'http://' + address:
            return Response(status_code=403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers.setdefault('Content-Security-Policy',
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        return response

    @app.get('/open/{key}')
    def open_page(key: str):
        if not hmac.compare_digest(key, server_token):
            raise HTTPException(404)
        response = RedirectResponse('/', status_code=303)
        response.set_cookie(cookie_name, server_token, httponly=True, samesite='strict')
        return response

    @app.get('/')
    def index():
        return FileResponse(HERE / 'index.html')

    app.mount('/assets', StaticFiles(directory=HERE / 'assets'), name='assets')

    @app.get('/api/status')
    def status():
        return flow.status()

    @app.get('/api/qr.png')
    def qr():
        return Response(flow.qr_image(), media_type='image/png')

    @app.post('/api/qr/refresh')
    def refresh_qr():
        flow.refresh_qr()
        return {'ok': True}

    @app.post('/api/select')
    def select(selection: Selection):
        flow.select(selection.group_ids, selection.sent_from, selection.sent_to)
        return {'ok': True}

    @app.post('/api/groups/refresh')
    def refresh_groups():
        flow.refresh_groups()
        return {'ok': True}

    @app.get('/api/results')
    def results():
        return flow.review_results()

    @app.post('/api/results/{item_id}/decision')
    def save_decision(item_id: str, choice: Decision):
        return {'decision': flow.decide(item_id, choice.expected, choice.value)}

    @app.post('/api/change-groups')
    def change_groups():
        flow.choose_again()
        return {'ok': True}

    @app.post('/api/back-to-results')
    def back_to_results():
        flow.cancel_group_change()
        return {'ok': True}

    @app.post('/api/stop')
    def stop():
        shutdown()
        return {'ok': True}

    return app


def local_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def main():
    if os.name != 'nt':
        raise RuntimeError('此安装包适用于 Windows x64。')
    # Per-run scratch. Do not load the user's original NapCat settings or QQ profile.
    local = Path(os.environ['LOCALAPPDATA']) / 'QQCompetitionFinder'
    local.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='session-', dir=local, ignore_cleanup_errors=True) as temp:
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
            address = f'127.0.0.1:{port}'
            key = secrets.token_urlsafe(32)
            napcat = NapCat(ASSISTANT.parent / 'napcat', Path(temp), local_port())
            bridge_ready = threading.Event()
            flow = Workflow(napcat, bridge_ready)
            app = create_app(flow, key, address, lambda: setattr(server, 'should_exit', True))
            phone = PhoneLink(flow)
            add_phone_controls(app, phone)
            add_component_routes(app, ComponentStore(local / 'plugins.sqlite3', HERE / 'pomodoro', HERE / 'timetable'))
            server = uvicorn.Server(uvicorn.Config(
                app, host='127.0.0.1', port=port, http='h11', ws='none',
                log_level='warning', access_log=False, proxy_headers=False,
            ))
            browser_error = threading.Event()
            starting = threading.Lock()

            def start_qq():
                try:
                    with flow.lock:
                        flow.notice = '正在准备 QQ 登录。'
                    bundle = prepare_runtime(napcat.bundle, local)
                    with starting:
                        if not flow.stop.is_set():
                            napcat.bundle = bundle
                            napcat.start()
                            bridge_ready.set()
                except (RuntimeError, OSError) as exc:
                    with flow.lock:
                        flow.notice = str(exc)
                        flow.stage = 'error'
                    flow.stop.set()

            def show():
                for _ in range(100):
                    if server.started:
                        try:
                            os.startfile(f'http://{address}/open/{key}')
                        except OSError:
                            browser_error.set()
                            server.should_exit = True
                        return
                    time.sleep(.05)
            try:
                threading.Thread(target=show, daemon=True).start()
                threading.Thread(target=start_qq, daemon=True).start()
                print('QQ群比赛检索正在运行。请在自动打开的网页扫码。', flush=True)
                server.run(sockets=[listener])
                if browser_error.is_set():
                    raise RuntimeError('打不开浏览器。请设置默认浏览器后重新启动。')
            finally:
                phone.stop()
                flow.stop.set()
                with starting:
                    napcat.close()


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError) as exc:
        print(f'启动失败：{exc}', file=sys.stderr)
        sys.exit(1)
