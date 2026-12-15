"""Keep the state of one login, group selection, and notice review session."""
import hashlib
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel

from app.models import TZ
from windows.oneclick.napcat import BridgeError, history, message_text
from windows.oneclick.notices import summarize

ID = re.compile(r'[0-9]{1,24}\Z')
REFRESH_SECONDS = 45
GROUP_RETRY_DELAYS = (2, 5, 10, 30)


class Decision(BaseModel):
    value: Literal['pending', 'confirmed', 'incomplete', 'dismissed']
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
                'result_revision': self.result_revision,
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

    def qr_image(self):
        with self.lock:
            if self.stage != 'login' or not self.qr_available:
                raise HTTPException(404)
            data = self.bridge.qr()
        if not data:
            raise HTTPException(404)
        return data

    def refresh_qr(self):
        with self.lock:
            if self.stage != 'login' or not self.credential:
                raise HTTPException(409, '二维码暂不可刷新。')
            credential = self.credential
        try:
            self.bridge.request('QQLogin/RefreshQRcode', credential=credential)
        except BridgeError:
            raise HTTPException(503, '二维码刷新失败，请稍后重试。') from None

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
            self.result_revision += 1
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

    def review_results(self):
        with self.lock:
            if self.stage != 'results':
                raise HTTPException(409)
            return sorted(
                (dict(item, id=key, decision=self.decisions.get(key, 'pending'), groups=item['groups'].copy())
                 for key, item in self.results.items()),
                key=lambda item: item['sent'], reverse=True,
            )

    def decide(self, item_id, expected, value):
        with self.lock:
            if self.stage != 'results' or item_id not in self.results:
                raise HTTPException(404, '这条通知暂时找不到，请刷新页面。')
            old = self.decisions.get(item_id, 'pending')
            if old != expected:
                raise HTTPException(409, '这条通知已经更新，请重新查看。')
            if old != value:
                self.decisions[item_id] = value
                self.result_revision += 1
            return value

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
