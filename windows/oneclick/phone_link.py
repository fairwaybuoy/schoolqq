"""Opt-in, single-phone access to the desktop notification review."""
import hmac
import ipaddress
import secrets
import socket
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from windows.oneclick.workflow import Decision

HERE = Path(__file__).resolve().parent
LAN_RANGES = tuple(ipaddress.IPv4Network(cidr) for cidr in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


def lan_addresses():
    try:
        records = socket.getaddrinfo(socket.gethostname(), 0, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        return []
    addresses = {ipaddress.IPv4Address(record[4][0]) for record in records}
    return [str(address) for network in reversed(LAN_RANGES) for address in sorted(addresses) if address in network]


class PhoneInvite(BaseModel):
    address: str | None = None


class PairCode(BaseModel):
    code: str = Field(pattern=r'^[A-Za-z0-9_-]{43}$')


class PhoneLink:
    def __init__(self, flow):
        self.flow = flow
        self.lock = threading.Lock()
        self.host = None
        self.port = None
        self.server = None
        self.thread = None
        self.code = ''
        self.expires = 0
        self.session = ''

    def invite(self, address=None):
        available = lan_addresses()
        if not available:
            raise HTTPException(409, '没有找到局域网地址。请先把电脑连上 Wi-Fi。')
        host = address or (self.host if self.host in available else available[0])
        if host not in available:
            raise HTTPException(422, '电脑的网络地址已变化，请重新连接。')
        with self.lock:
            if self.host != host or not self.thread or not self.thread.is_alive():
                self._stop()
                listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    listener.bind((host, 0))
                    listener.listen()
                except OSError as exc:
                    listener.close()
                    raise HTTPException(503, '暂时无法开启手机连接。请检查电脑的网络。') from exc
                self.host, self.port = listener.getsockname()
                app = create_phone_app(self, f'{self.host}:{self.port}')
                server = uvicorn.Server(uvicorn.Config(
                    app, host=self.host, port=self.port, http='h11', ws='none',
                    lifespan='off', access_log=False, log_level='warning', proxy_headers=False,
                ))

                def run():
                    with listener:
                        server.run(sockets=[listener])

                self.server = server
                self.thread = threading.Thread(target=run, name='schoolqq-phone', daemon=True)
                self.thread.start()
            self.code = secrets.token_urlsafe(32)
            self.expires = time.monotonic() + 300
            return {'url': f'http://{self.host}:{self.port}/#{self.code}',
                    'addresses': available, 'address': self.host}

    def pair(self, code):
        with self.lock:
            if not self.code or time.monotonic() >= self.expires or not hmac.compare_digest(self.code, code):
                raise HTTPException(401, '连接码已过期或已使用。请在电脑上生成新码。')
            self.code = ''
            self.session = secrets.token_urlsafe(32)
            return self.session

    def authorized(self, session):
        with self.lock:
            return bool(self.session) and hmac.compare_digest(self.session.encode(), session.encode())

    def _stop(self):
        if self.server:
            self.server.should_exit = True
        self.host = self.port = self.server = self.thread = None
        self.code = self.session = ''

    def stop(self):
        with self.lock:
            self._stop()


def create_phone_app(link, address):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    cookie = 'schoolqq_phone_' + address.rsplit(':', 1)[1]

    @app.middleware('http')
    async def check_phone(request, call_next):
        if request.headers.get('host') != address:
            return Response(status_code=400)
        if request.method == 'POST' and request.headers.get('origin') != 'http://' + address:
            return Response(status_code=403)
        if (request.url.path.startswith('/api/') and request.url.path != '/api/pair'
                and not link.authorized(request.cookies.get(cookie, ''))):
            return Response(status_code=401)
        response = await call_next(request)
        response.headers.update({
            'Cache-Control': 'no-store',
            'Referrer-Policy': 'no-referrer',
            'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        })
        return response

    @app.get('/')
    def index():
        return FileResponse(HERE / 'phone.html')

    app.mount('/assets', StaticFiles(directory=HERE / 'assets'), name='assets')

    @app.post('/api/pair')
    def pair(invite: PairCode, response: Response):
        response.set_cookie(cookie, link.pair(invite.code), httponly=True, samesite='strict')
        return {'ok': True}

    @app.get('/api/notices')
    def notices(revision: int = -1):
        flow = link.flow
        with flow.lock:
            return {'stage': flow.stage, 'revision': flow.result_revision,
                    'items': flow.review_results() if flow.stage == 'results' and revision != flow.result_revision else None}

    @app.post('/api/notices/{item_id}/decision')
    def decide(item_id: str, decision: Decision):
        return {'decision': link.flow.decide(item_id, decision.expected, decision.value)}

    return app


def add_phone_controls(app, link):
    @app.post('/api/phone/connect')
    def connect(invite: PhoneInvite):
        return link.invite(invite.address)

    @app.post('/api/phone/disconnect')
    def disconnect():
        link.stop()
        return {'ok': True}
