"""Installed component packages and their isolated application state."""
import io
import json
import re
import sqlite3
import zipfile
from contextlib import closing

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

MAX_PACKAGE = 1024 * 1024
MAX_STATE = 256 * 1024
COMPONENT_POLICY = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'; "
    "form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
)


class Manifest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    id: str = Field(pattern=r'^[a-z][a-z0-9-]{1,39}$')
    name: str = Field(min_length=1, max_length=40)
    version: str = Field(pattern=r'^\d{1,4}\.\d{1,4}\.\d{1,4}$')
    description: str = Field(default='', max_length=160)
    api: Literal[1]


class Enabled(BaseModel):
    enabled: bool


def read_package(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if {entry.filename for entry in entries} != {'manifest.json','index.html'} or len(entries) != 2:
            raise ValueError('包内应有 manifest.json 和 index.html')
        if sum(entry.file_size for entry in entries) > MAX_PACKAGE:
            raise ValueError('组件解压后不能超过 1 MB')
        manifest = Manifest.model_validate_json(archive.read('manifest.json'))
        page = archive.read('index.html').decode('utf-8')
        if not page.strip() or manifest.id == 'qq-notices':
            raise ValueError('组件页面为空或名称已保留')
        return manifest, page


def builtin_html(directory):
    def include(match):
        filename, suffix = match.groups()
        tag = 'script' if suffix == 'js' else 'style'
        text = (directory / filename).read_text(encoding='utf-8')
        if re.search(r'</' + tag, text, re.IGNORECASE):
            raise ValueError(f'组件资源包含结束标签：{filename}')
        return f'<{tag}>\n{text}\n</{tag}>'

    page = (directory / 'index.html').read_text(encoding='utf-8')
    return re.sub(r'<!-- inline:([a-z0-9.-]+\.(js|css)) -->', include, page)


class ComponentStore:
    def __init__(self, path, *builtins):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS components (
                id TEXT PRIMARY KEY, meta TEXT NOT NULL, page TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1, builtin INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL DEFAULT 'null')''')
            for builtin in builtins:
                if not builtin.is_dir():
                    continue
                manifest = Manifest.model_validate_json((builtin / 'manifest.json').read_bytes())
                page = builtin_html(builtin)
                db.execute('''INSERT INTO components(id, meta, page, builtin) VALUES(?,?,?,1)
                    ON CONFLICT(id) DO UPDATE SET meta=excluded.meta, page=excluded.page, builtin=1''',
                    (manifest.id, manifest.model_dump_json(), page))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def list(self):
        with closing(self.connect()) as db:
            return [dict(json.loads(row['meta']), enabled=bool(row['enabled']), builtin=bool(row['builtin']))
                    for row in db.execute('SELECT meta, enabled, builtin FROM components ORDER BY builtin DESC, id')]

    def install(self, manifest, page):
        with closing(self.connect()) as db, db:
            result = db.execute('''INSERT INTO components(id, meta, page) VALUES(?,?,?)
                ON CONFLICT(id) DO NOTHING''', (manifest.id,manifest.model_dump_json(),page))
            if not result.rowcount:
                raise HTTPException(409, '这个组件已经安装。卸载旧版后可导入新版。')

    def enabled_component(self, key):
        with closing(self.connect()) as db:
            row = db.execute('SELECT page, state FROM components WHERE id=? AND enabled=1',(key,)).fetchone()
            if row is None:
                raise HTTPException(404, '组件尚未启用。')
            return row


def add_component_routes(app, store):
    @app.get('/api/components')
    def installed():
        return store.list()

    async def limited_body(request, limit):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                raise HTTPException(413, '文件超过大小限制。')
            data.extend(chunk)
        return data

    @app.post('/api/components/import', status_code=201)
    async def import_package(request: Request):
        data = await limited_body(request, MAX_PACKAGE)
        try:
            manifest, page = read_package(data)
        except (ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile):
            raise HTTPException(422, '组件包无效。请选择符合班讯格式的组件文件。') from None
        store.install(manifest,page)
        return {'id':manifest.id}

    @app.post('/api/components/{key}/enabled')
    def set_enabled(key: str, selection: Enabled):
        with closing(store.connect()) as db, db:
            if not db.execute('UPDATE components SET enabled=? WHERE id=?',(selection.enabled,key)).rowcount:
                raise HTTPException(404, '找不到这个组件。')
        return {'ok':True}

    @app.post('/api/components/{key}/remove')
    def remove(key: str):
        with closing(store.connect()) as db, db:
            if not db.execute('DELETE FROM components WHERE id=? AND builtin=0',(key,)).rowcount:
                raise HTTPException(404, '这个组件不能卸载。')
        return {'ok':True}

    @app.get('/api/components/{key}/state')
    def read_state(key: str):
        return json.loads(store.enabled_component(key)['state'])

    @app.post('/api/components/{key}/state')
    async def save_state(request: Request, key: str):
        data = await limited_body(request, MAX_STATE)
        try:
            state = json.dumps(json.loads(data),ensure_ascii=False,allow_nan=False)
        except (ValueError, RecursionError):
            raise HTTPException(422, '组件的数据格式无效。') from None
        with closing(store.connect()) as db, db:
            if not db.execute('UPDATE components SET state=? WHERE id=? AND enabled=1',(state,key)).rowcount:
                raise HTTPException(404, '组件尚未启用。')
        return {'ok':True}

    @app.get('/components/{key}')
    def show_component(key: str):
        return Response(store.enabled_component(key)['page'], media_type='text/html', headers={
            'Content-Security-Policy':COMPONENT_POLICY,
            'Permissions-Policy':'camera=(), microphone=(), geolocation=(), usb=(), clipboard-read=(), clipboard-write=()',
        })
