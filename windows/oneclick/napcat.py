"""Run NapCat and read history from selected QQ groups."""
import hashlib
import json
import os
import re
import secrets
import subprocess
from datetime import datetime

import httpx

from app.models import TZ

PNG = b'\x89PNG\r\n\x1a\n'
PAGE_SIZE = 100
PAGE_DELAY = .2


class BridgeError(Exception):
    pass


class NapCat:
    def __init__(self, bundle, runtime, port):
        self.bundle = bundle
        self.runtime = runtime
        self.token = secrets.token_hex(24)
        self.port = port
        self.process = None

    def start(self):
        cfg = self.runtime / 'napcat' / 'config'
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / 'webui.json').write_text(json.dumps({
            'host': '127.0.0.1', 'port': self.port, 'token': self.token,
            'autoLoginAccount': '', 'accessControlMode': 'whitelist',
            'ipWhitelist': ['127.0.0.1', '::ffff:127.0.0.1', '::1'],
        }), encoding='utf-8')
        env = dict(os.environ)
        for key in list(env):
            if key.startswith('NAPCAT_') or key == 'NODE_OPTIONS':
                del env[key]
        profile = self.runtime / 'profile'
        for name, path in {
            'USERPROFILE': profile, 'APPDATA': profile / 'AppData/Roaming',
            'LOCALAPPDATA': profile / 'AppData/Local', 'NAPCAT_WORKDIR': cfg.parent,
        }.items():
            path.mkdir(parents=True, exist_ok=True)
            env[name] = str(path)
        env['NAPCAT_DISABLE_MULTI_PROCESS'] = '1'
        self.process = subprocess.Popen(
            [str(self.bundle / 'node.exe'), str(self.bundle / 'index.js')],
            cwd=self.runtime, env=env, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def exited(self):
        return self.process is not None and self.process.poll() is not None

    def close(self):
        if self.process and not self.exited():
            self.process.terminate()
            self.process.wait(timeout=8)

    def request(self, path, payload=None, credential=None):
        try:
            result = httpx.post(
                f'http://127.0.0.1:{self.port}/api/{path}', json=payload or {},
                headers={'Authorization': f'Bearer {credential}'} if credential else {},
                timeout=12, trust_env=False,
            )
            result.raise_for_status()
            data = result.json()
            if data.get('code') == 0:
                return data.get('data')
            message = str(data.get('message', ''))
            if re.fullmatch(r'消息(?:-?[0-9]+|undefined)不存在', message):
                return {'messages': []}
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
        raise BridgeError('NapCat 暂未响应或拒绝了请求')

    def login(self):
        hashed = hashlib.sha256((self.token + '.napcat').encode()).hexdigest()
        response = self.request('auth/login', {'hash': hashed})
        credential = (response or {}).get('Credential')
        if not isinstance(credential, str) or not credential:
            raise BridgeError('无法连接扫码服务')
        return credential

    def status(self, credential):
        return self.request('QQLogin/CheckLoginStatus', credential=credential)

    def action(self, credential, action, **params):
        # The product only uses these two read actions.
        if action not in ('get_group_list', 'get_group_msg_history'):
            raise ValueError('Unsupported action')
        data = self.request('Debug/call', {'action': action, 'params': params}, credential)
        if isinstance(data, dict) and 'retcode' in data:
            if data['retcode'] != 0:
                raise BridgeError('QQ 未返回群消息')
            return data.get('data')
        return data

    def qr(self):
        try:
            data = (self.runtime / 'napcat/cache/qrcode.png').read_bytes()
            if data.startswith(PNG) and len(data) < 512_000:
                return data
        except OSError:
            pass
        return None


def message_text(message):
    segments = message.get('message')
    if isinstance(segments, str):
        return re.sub(r'\[CQ:[^\]]*\]', '', segments)[:16000], False, False
    text, image, attachment = [], False, False
    for segment in (segments or []):
        if not isinstance(segment, dict):
            continue
        data = segment.get('data') or {}
        if segment.get('type') == 'text':
            text.append(str(data.get('text', '')))
        elif segment.get('type') == 'image':
            image = True
        elif segment.get('type') in ('file', 'forward'):
            attachment = True
            if data.get('file'):
                text.append('\n附件：' + str(data['file']).rsplit('.', 1)[0])
        elif segment.get('type') == 'json':
            try:
                news = json.loads(data['data']).get('meta', {}).get('news', {})
                text.append('\n' + str(news.get('title') or ''))
            except (KeyError, ValueError, AttributeError, TypeError):
                pass
    return ''.join(text).strip()[:16000], image, attachment


def history(bridge, credential, group_id, on_page, stop, cancelled, sent_from, sent_to, previous_head):
    anchor = None
    head = None
    reverse = True
    tried_other_direction = False
    while not stop.is_set() and not cancelled():
        payload = {
            'group_id': group_id, 'count': PAGE_SIZE,
            'disable_get_url': True, 'parse_mult_msg': False,
        }
        if anchor is not None:
            payload.update(message_seq=anchor[1], reverse_order=reverse)
        raw = bridge.action(credential, 'get_group_msg_history', **payload)
        if not isinstance(raw, dict) or not isinstance(raw.get('messages'), list):
            raise BridgeError('QQ 返回的历史格式无法读取')
        if not raw['messages']:
            return 'available', head
        rows = []
        page_ids = set()
        for msg in raw['messages']:
            if not isinstance(msg, dict) or str(msg.get('group_id')) != group_id:
                continue
            msg_id = str(msg.get('message_id', ''))
            if not re.fullmatch(r'-?\d{1,30}', msg_id) or msg_id in page_ids:
                continue
            try:
                when = (int(msg['time']), int(msg.get('message_seq') or 0), int(msg_id))
                datetime.fromtimestamp(when[0], TZ)
            except (TypeError, ValueError, AttributeError, OverflowError, OSError):
                continue
            if anchor and when >= anchor[0]:
                continue
            rows.append((when, msg_id, msg))
            page_ids.add(msg_id)
        if not rows:
            if anchor and not tried_other_direction:
                reverse = not reverse
                tried_other_direction = True
                continue
            return 'partial', head
        rows.sort(key=lambda row: row[0])
        if head is None:
            head = rows[-1][0]
        filtered = []
        reached_start = False
        for row in rows:
            when = row[0]
            day = datetime.fromtimestamp(when[0], TZ).date()
            if (sent_from and day < sent_from) or (previous_head and when <= previous_head):
                reached_start = True
            elif not sent_to or day <= sent_to:
                filtered.append(row)
        if filtered:
            on_page(filtered)
        if reached_start:
            return 'available', head
        anchor = rows[0][:2]
        tried_other_direction = False
        stop.wait(PAGE_DELAY)
    return 'stopped', head
