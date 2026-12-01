"""Local Windows launcher and selected-group reader for the bundled NapCat."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel, field_validator

HERE = Path(__file__).resolve().parent
ASSISTANT = HERE.parents[1]
sys.path.insert(0, str(ASSISTANT))
from app.dates import DATE_RE, TIME_RE, parse_moment
from app.models import TZ

COMPETITION = re.compile(r'比赛|竞赛|大赛|商赛|联赛|选拔赛|杯[”」]|挑战杯|赛事|参赛|赛道|评选|文创征集|作品征集')
SCHEDULE = re.compile(r'班会|会议|讲座|培训|集合|签到|座谈|报到|体检|宣讲|活动|调课|补课|考试|缴费|交费|交材料|交作业|交表|提交|上交|报送')
SCHEDULE_NOTICE = re.compile(r'通知|安排|请|须|需|开始|时间|地点|参加|举办|举行|截止|截至|另行通知|待定')
NOTICE = re.compile(r'报名|投稿|征集|参赛|截止|选拔|提交|报名表|通知|赛道|举行|举办|比赛时间|开赛')
ONLINE = re.compile(r'线上.{0,10}(?:投稿|提交|参赛)|网上.{0,10}(?:投稿|提交|参赛)|发送至.{0,8}邮箱|邮箱.{0,8}(?:投稿|提交)|投稿.{0,8}邮箱|(?:邮件|发至|发送).{0,28}[\w.+-]+@')
AI = re.compile(r'AI.?辅助|AI.?创作|AIGC|人工智能|生成式|AI数字', re.I)
AI_PROHIBITED = re.compile(r'(?:禁止|不得|严禁|不允许).{0,16}(?:AI|人工智能)', re.I)
DEADLINE = re.compile(r'截止|截至|最迟|(?:[日号点时]|今天|明天|后天|今晚|\d{2}:\d{2})\s*(?:之前|前)')
ID = re.compile(r'[0-9]{1,24}\Z')
PNG = b'\x89PNG\r\n\x1a\n'
PAGE_SIZE, PAGE_DELAY, REFRESH_SECONDS = 100, .2, 45
GROUP_RETRY_DELAYS = (2, 5, 10, 30)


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


def notice_date_range(clause, start_text, end_text, sent, section):
    if re.search(r'报名|投稿|征集时间|提交时间|交稿|截止|截至', clause):
        label = ('报名截止' if '报名' in clause else
                 '交作品截止' if re.search(r'投稿|作品|交稿', clause) else '截止时间')
    elif (SCHEDULE.search(clause) or re.search(r'举行|举办|比赛时间|比赛日期|初赛|复赛|决赛|开赛|日程安排', clause)
          or (section == 'schedule' and re.match(r'\s*(?:时间|日期|\d|今天|明天|后天)', clause))):
        label = '比赛时间' if section == 'competition' else '日程时间'
    else:
        return None
    start = parse_moment(start_text, sent, clause)
    if not start:
        return None
    # A short end such as “3日” belongs to the stated start month.
    end_token = DATE_RE.match(end_text).group()
    start_day = datetime.fromisoformat(start.value[:10])
    if re.fullmatch(r'\d{1,2}\s*[日号]', end_token):
        end_text = f'{start_day.year}年{start_day.month}月' + end_text
    elif '月' in end_token and '年' not in end_token:
        end_text = f'{start_day.year}年' + end_text
    end = parse_moment(end_text, sent, clause)
    if not end or end.value[:10] < start.value[:10] or (
            start.precision == end.precision == 'minute' and end.value < start.value):
        return None
    deadline = '截止' in label
    date = {'label': label, 'value': end.value if deadline else start.value,
            'uncertain': start.needs_confirmation or end.needs_confirmation, 'raw': clause.strip()[:180]}
    if not deadline:
        date['end_value'] = end.value
    return date


def range_texts(clause, matches):
    if len(matches) == 2:
        first, last = matches
        between = clause[first.end():last.start()].strip()
        if re.fullmatch(r'(?:(?:上午|下午|晚上|中午)?\s*\d{1,2}(?:[:：]\d{2}|点(?:半|\d{1,2}分)?))?\s*(?:至|到|[—–~～－-])', between):
            return clause[first.start():last.start()], clause[last.start():]
    elif len(matches) == 1:
        day = matches[0]
        clocks = list(TIME_RE.finditer(clause, day.end()))
        if len(clocks) == 2:
            first, last = clocks
            separator = clause[first.end():last.start()]
            if re.fullmatch(r'\s*(?:至|到|[—–~～－-])\s*(?:凌晨|早上|上午|中午|下午|晚上)?\s*', separator):
                end_clock = re.split(r'至|到|[—–~～－-]', clause[first.end():last.end()], maxsplit=1)[1].strip()
                # “下午2点到4点”共用时段，但“下午2点到16:00”已写明24小时制。
                period = re.search(r'(下午|晚上|中午)\s*\d', clause[day.end():first.end()])
                hour = re.match(r'(\d{1,2})', end_clock)
                if period and hour and int(hour[1]) < 12:
                    end_clock = period[1] + end_clock
                return clause[day.start():first.end()], day.group() + ' ' + end_clock
    return None


def summarize(text, sent):
    if COMPETITION.search(text):
        if not NOTICE.search(text):
            return None
        section, cue = 'competition', COMPETITION
    elif SCHEDULE.search(text) and (SCHEDULE_NOTICE.search(text) or DATE_RE.search(text)):
        section, cue = 'schedule', SCHEDULE
    else:
        return None

    title = next((line.strip('【】 \t📢') for line in text.splitlines()
                  if cue.search(line) and len(line.strip()) >= 2), '')
    title = re.sub(r'^(?:附件[：:]|关于开展|关于举办|重要通知[】 ]*)', '', title)
    if section == 'competition':
        named = re.search(r'^[^，,；;。！!：:\n]{3,90}?(?:大赛|竞赛|比赛|商赛|联赛|选拔赛|评选|征集活动|挑战杯)(?!的)', title)
        title = named.group() if named else title
    title = title[:88].strip('【】 ')
    if len(title) < 2:
        return None

    dates = {}
    deferred = re.compile(r'延至|延长|另行通知|待定|暂定|取消')
    for line in re.split(r'[。；;！!\n]', text):
        for clause in re.split(r'[，,]', line):
            if deferred.search(clause) or re.search(r'(?:发布|发文|印发|转发|落款)(?:日期|时间)\s*[:：]', clause):
                continue
            matches = list(DATE_RE.finditer(clause))
            endpoints = range_texts(clause, matches)
            if endpoints:
                span = notice_date_range(clause, *endpoints, sent, section)
                if span:
                    dates[(span['label'], span['value'], span.get('end_value'))] = span
                continue
            if len(matches) != 1:
                continue
            is_deadline = bool(DEADLINE.search(clause))
            if not is_deadline and re.search(r'报名(?:时间|日期|开始)|开始报名', clause):
                continue
            if not is_deadline and section == 'competition' and not re.search(
                r'比赛时间|竞赛时间|初赛|复赛|决赛|开赛|举行|举办|比赛日期', clause
            ):
                continue
            if not is_deadline and not (DATE_RE.fullmatch(clause.strip()) and section == 'schedule') and not re.search(r'时间|日期|参加|举行|举办|签到|开始|集合|上午|下午|晚[上间]|\d+[点:：]|^\s*20\d{2}年\d{1,2}月', clause) and not cue.search(clause):
                continue
            moment = parse_moment(clause, sent, clause)
            if moment is None:
                continue
            if is_deadline:
                label = ('报名截止' if '报名' in clause else '交作品截止'
                         if re.search(r'投稿|作品|交稿', clause) else '截止时间')
            else:
                label = '比赛时间' if section == 'competition' else '日程时间'
            dates[(label, moment.value)] = {
                'label': label, 'value': moment.value, 'uncertain': moment.needs_confirmation,
                'raw': clause.strip()[:180],
            }
    return {
        'section': section, 'title': title, 'dates': list(dates.values()),
        'online': section == 'competition' and bool(ONLINE.search(text))
        and not re.search(r'(?:不接受|不支持|禁止)线上(?:投稿|提交|参赛)', text),
        'ai': section == 'competition' and bool(AI.search(text)) and not AI_PROHIBITED.search(text),
        'ai_restricted': section == 'competition' and bool(AI_PROHIBITED.search(text)),
        'text': text, 'sent': sent.isoformat(),
    }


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


class Decision(BaseModel):
    value: Literal['confirmed', 'incomplete', 'dismissed']
    expected: Literal['pending', 'confirmed', 'incomplete', 'dismissed']


class Workflow:
    def __init__(self, bridge, bridge_ready=None):
        self.bridge = bridge
        self.bridge_ready = bridge_ready
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.credential = None
        self.qr_available = False
        self.stage = 'starting'
        self.notice = ''
        self.groups = {}
        self.group_list_state = 'loading'
        self.group_read_attempts = 0
        self.next_group_read = 0
        self.selected = {}
        self.sent_from = self.sent_to = None
        self.heads = {}
        self.results = {}
        self.decisions = {}
        self.result_revision = 0
        self.seen = {}
        self.coverage = {}
        self.scan_id = 0
        self.next_scan = 0

    def status(self):
        with self.lock:
            return {
                'stage': self.stage, 'notice': self.notice,
                'qr': self.qr_available, 'groups': list(self.groups.values()) if self.stage == 'groups' else [],
                'group_list_state': self.group_list_state,
                'sent_from': self.sent_from.isoformat() if self.sent_from else None,
                'sent_to': self.sent_to.isoformat() if self.sent_to else None,
                'selected': list(self.selected.values()),
                'coverage': [coverage.copy() for coverage in self.coverage.values()],
                'result_count': len(self.results), 'result_revision': self.result_revision,
            }

    def run(self):
        failures = 0
        while not self.stop.is_set():
            try:
                self.tick()
                failures = 0
            except (BridgeError, ValueError, TypeError, AttributeError):
                failures += 1
                if failures % 4 == 0:
                    self.credential = None
                if failures >= 4:
                    with self.lock:
                        if self.stage in ('starting', 'login', 'groups'):
                            self.notice = '正在重连 QQ 登录服务。'
                        if self.stage == 'results':
                            self.notice = '连接暂时中断，已读取的结果仍可查看。'
            if self.stop.wait(1.5):
                return

    def tick(self):
        if self.bridge_ready is not None and not self.bridge_ready.is_set():
            return
        if self.bridge.exited():
            with self.lock:
                self.notice = 'QQ 登录服务已退出。请关闭窗口后重新启动。'
                if self.stage not in ('scan', 'results'):
                    self.stage = 'error'
            self.stop.set()
            return
        if self.credential is None:
            self.credential = self.bridge.login()
        connection = self.bridge.status(self.credential)
        ready = isinstance(connection, dict) and connection.get('isLogin') is True
        if not ready:
            with self.lock:
                if self.stage in ('scan', 'results'):
                    self.notice = 'QQ 连接暂时中断，重新连接后会继续检查所选群。'
                    return
                phase = (connection or {}).get('loginPhase')
                self.stage = 'login'
                self.qr_available = bool(self.bridge.qr()) and phase in ('waiting_qrcode', 'qrcode_scanned')
                login_error = str((connection or {}).get('loginError') or '')
                self.notice = (
                    '已扫码，请在手机 QQ 确认。' if phase == 'qrcode_scanned'
                    else '正在完成登录，请稍等。' if phase == 'initializing'
                    else '二维码已过期，可点「刷新二维码」。' if '过期' in login_error
                    else '登录遇到问题。请查看手机 QQ 的提示，或刷新二维码。' if login_error
                    else ''
                )
            return
        with self.lock:
            if self.stage in ('starting', 'login'):
                self.stage = 'groups'
                self.groups = {}
                self.notice = ''
                self.qr_available = False
                self.refresh_groups()
            stage = self.stage
            group_read_due = time.monotonic() >= self.next_group_read
        if stage == 'groups' and group_read_due:
            self.read_groups()
        elif stage == 'results' and time.monotonic() >= self.next_scan:
            self.scan(self.scan_id, initial=False)

    def refresh_groups(self):
        with self.lock:
            if self.stage != 'groups':
                raise HTTPException(409, '请在选群页面重新读取群列表。')
            self.group_list_state = 'ready' if self.groups else 'loading'
            self.group_read_attempts = 0
            self.next_group_read = 0

    def read_groups(self):
        try:
            rows = self.bridge.action(self.credential, 'get_group_list', no_cache=True)
            if not isinstance(rows, list):
                raise BridgeError('暂未取得群列表')
            groups = {}
            for row in rows:
                if isinstance(row, dict):
                    group_id = str(row.get('group_id'))
                    if ID.fullmatch(group_id):
                        groups[group_id] = {'id': group_id, 'name': str(row.get('group_name') or group_id)[:120]}
            if rows and not groups:
                raise BridgeError('群列表暂时无法读取')
        except BridgeError:
            groups = None

        with self.lock:
            if self.stage != 'groups':
                return
            self.notice = ''
            if groups:
                self.groups = dict(sorted(groups.items(), key=lambda item: item[1]['name']))
                self.group_list_state = 'ready'
                self.next_group_read = float('inf')
                return
            self.group_read_attempts += 1
            delay = GROUP_RETRY_DELAYS[min(self.group_read_attempts, len(GROUP_RETRY_DELAYS)) - 1]
            self.next_group_read = time.monotonic() + delay
            if groups is None:
                self.group_list_state = 'error'
            else:
                self.groups = {}
                self.group_list_state = 'empty' if self.group_read_attempts >= len(GROUP_RETRY_DELAYS) else 'loading'

    def select(self, ids, sent_from=None, sent_to=None):
        with self.lock:
            if self.stage != 'groups':
                raise HTTPException(409, '请扫码登录后再选群。')
            if not ids or len(ids) != len(set(ids)) or any(i not in self.groups for i in ids):
                raise HTTPException(422, '请从列表中勾选至少一个群。')
            if sent_from and sent_to and sent_from > sent_to:
                raise HTTPException(422, '开始日期应早于或等于结束日期。')
            self.sent_from, self.sent_to = sent_from, sent_to
            self.heads = {}
            self.selected = {i: self.groups[i] for i in ids}
            self.results = {}
            self.seen = {i: set() for i in ids}
            self.coverage = {i: {
                'id': i, 'name': self.groups[i]['name'], 'total': 0, 'images': 0, 'attachments': 0,
                'oldest': None, 'newest': None, 'state': 'waiting',
            } for i in ids}
            self.notice = ''
            self.stage = 'scan'
            self.scan_id += 1
            threading.Thread(target=self.scan, args=(self.scan_id,), daemon=True).start()

    def scan(self, scan_id, initial=True):
        with self.lock:
            selected = list(self.selected)
            credential = self.credential
        with ThreadPoolExecutor(max_workers=3) as pool:
            tasks = [pool.submit(self.scan_group, i, scan_id, credential, initial) for i in selected]
            for task in as_completed(tasks):
                task.result()
        with self.lock:
            if scan_id == self.scan_id:
                self.stage = 'results'
                self.notice = ''
                self.next_scan = time.monotonic() + REFRESH_SECONDS

    def scan_group(self, group_id, scan_id, credential, initial):
        with self.lock:
            if scan_id != self.scan_id or self.stop.is_set():
                return
            coverage = self.coverage[group_id]
            sent_from, sent_to = self.sent_from, self.sent_to
            previous_head = self.heads.get(group_id)
            if not initial and sent_to and sent_to < datetime.now(TZ).date() and coverage['state'] != 'failed':
                return
            coverage['state'] = 'reading' if initial else coverage['state']

        def accept(rows):
            with self.lock:
                if scan_id != self.scan_id:
                    return
                seen = self.seen[group_id]
                for when, mid, message in rows:
                    if mid in seen:
                        continue
                    seen.add(mid)
                    sent = datetime.fromtimestamp(when[0], TZ)
                    sent_iso = sent.isoformat()
                    coverage['total'] += 1
                    coverage['oldest'] = min(coverage['oldest'] or sent_iso, sent_iso)
                    coverage['newest'] = max(coverage['newest'] or sent_iso, sent_iso)
                    text, image, attachment = message_text(message)
                    coverage['images'] += image
                    coverage['attachments'] += attachment
                    candidate = summarize(text, sent)
                    if candidate:
                        candidate['group'] = coverage['name']
                        # Merge identical notices while retaining dates and sources for different updates.
                        normalized = ' '.join(text.split())
                        dates = '|'.join(sorted(moment['value'] for moment in candidate['dates']))
                        key = hashlib.sha256(f'{normalized}\n{dates}'.encode()).hexdigest()
                        old = self.results.get(key)
                        if old is None:
                            candidate['groups'] = [coverage['name']]
                            self.results[key] = candidate
                            self.result_revision += 1
                        elif coverage['name'] not in old['groups']:
                            old['groups'].append(coverage['name'])
                            self.result_revision += 1
        try:
            state, head = history(self.bridge, credential, group_id, accept, self.stop,
                                  lambda: scan_id != self.scan_id, sent_from, sent_to, previous_head)
        except (BridgeError, TypeError, ValueError, AttributeError):
            state, head = 'failed', None
        with self.lock:
            if scan_id == self.scan_id:
                if head and state in ('available','partial'):
                    self.heads[group_id] = max(previous_head or head, head)
                if initial or state != 'available' or coverage['state'] != 'partial':
                    coverage['state'] = state

    def choose_again(self):
        with self.lock:
            if self.stage != 'results':
                raise HTTPException(409, '请等待当前检索完成。')
            self.scan_id += 1
            self.notice = ''
            self.stage = 'groups'

    def cancel_group_change(self):
        with self.lock:
            if self.stage != 'groups' or not self.selected:
                raise HTTPException(409, '还没有可返回的结果。')
            self.stage = 'results'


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

    @app.get('/assets/{name}')
    def assets(name: str):
        if name not in ('app.js', 'style.css', 'components.js'):
            raise HTTPException(404)
        return FileResponse(HERE / name)

    @app.get('/api/status')
    def status():
        return flow.status()

    @app.get('/api/qr.png')
    def qr():
        with flow.lock:
            if flow.stage != 'login' or not flow.qr_available:
                raise HTTPException(404)
            data = flow.bridge.qr()
        if not data:
            raise HTTPException(404)
        return Response(data, media_type='image/png')

    @app.post('/api/qr/refresh')
    def refresh_qr():
        with flow.lock:
            if flow.stage != 'login' or not flow.credential:
                raise HTTPException(409, '二维码暂不可刷新。')
            credential = flow.credential
        try:
            flow.bridge.request('QQLogin/RefreshQRcode', credential=credential)
        except BridgeError:
            raise HTTPException(503, '二维码刷新失败，请稍后重试。') from None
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
        with flow.lock:
            if flow.stage != 'results':
                raise HTTPException(409)
            return sorted(
                (dict(item, id=key, decision=flow.decisions.get(key, 'pending'), groups=item['groups'].copy())
                 for key, item in flow.results.items()),
                key=lambda item: item['sent'], reverse=True,
            )

    @app.post('/api/results/{item_id}/decision')
    def save_decision(item_id: str, choice: Decision):
        with flow.lock:
            if flow.stage != 'results' or item_id not in flow.results:
                raise HTTPException(404, '这条通知暂时找不到，请刷新页面。')
            old = flow.decisions.get(item_id, 'pending')
            if old != choice.expected:
                raise HTTPException(409, '这条通知已经更新，请重新查看。')
            if old != choice.value:
                flow.decisions[item_id] = choice.value
                flow.result_revision += 1
            return {'decision': choice.value}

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
    from windows.oneclick.components import ComponentStore, add_component_routes
    from windows.oneclick.runtime_setup import prepare_runtime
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
            add_component_routes(app, ComponentStore(local / 'plugins.sqlite3', HERE / 'pomodoro'))
            server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning', access_log=False, proxy_headers=False))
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
                flow.stop.set()
                with starting:
                    napcat.close()


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError) as exc:
        print(f'启动失败：{exc}', file=sys.stderr)
        sys.exit(1)
