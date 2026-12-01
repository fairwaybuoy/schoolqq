'use strict';

const $ = id => document.getElementById(id);
const groupsDialog = $('groups');
const selected = new Set();
let stage = '', groups = [], results = [], lastQr = 0, lastRevision = -1, stopped = false;
let selectedBusy = false;
let groupListState = 'loading', groupNotice = '', groupPollFailed = false;
let refreshingGroups = false;
let canReturn = false;
let activeArea = 'competition';
const areaDates = {competition:{}, schedule:{}};
const saving = new Set();
let latestResultRequest = 0;
let resultsLoaded = false, renderedAt = 0;
let nextDateChange = Infinity;
let coverage = [];
const displayTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const shanghaiDay = new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Shanghai'});

function create(tag, text, classes) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (classes) node.className = classes;
  return node;
}

async function api(path, body) {
  const response = await fetch('/api/' + path, body === undefined ? {} : {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === 'string' ? data.detail : '服务暂不可用，请稍后重试。');
  }
  return response.json();
}

function alert(message) {
  $('alert').textContent = message;
  $('alert').hidden = !message;
}

function renderGroups() {
  const query = $('group-search').value.normalize('NFKC').toLowerCase().trim();
  const visible = groups.filter(g => (g.name + ' ' + g.id).normalize('NFKC').toLowerCase().includes(query));
  const rows = visible.map(group => {
    const label = create('label', undefined, 'group-row');
    const checkbox = create('input');
    checkbox.type = 'checkbox';
    checkbox.checked = selected.has(group.id);
    checkbox.addEventListener('change', () => {
      if (checkbox.checked) selected.add(group.id);
      else selected.delete(group.id);
      selectionCount();
    });
    label.append(checkbox, create('span', group.name, 'group-name'), create('span', group.id, 'quiet'));
    return label;
  });
  $('group-options').replaceChildren(...rows);
  const message = groupNotice || (groups.length
    ? (rows.length ? '' : '未找到符合条件的群。请换个群名或群号。')
    : {
      loading:'正在读取 QQ 群聊…',
      empty:'QQ 暂未返回群聊，程序会自动再试。',
      error:'群聊暂时读取失败，程序会自动再试。',
    }[groupListState]);
  $('group-empty').textContent = message || '';
  $('group-empty').hidden = !message;
  $('group-search').hidden = !groups.length;
  $('refresh-groups').hidden = !['empty','error'].includes(groupListState);
  $('refresh-groups').disabled = refreshingGroups;
  selectionCount();
}

function updateGroupPicker(data) {
  const opening = !groupsDialog.open;
  if (opening) {
    canReturn = data.selected.length > 0;
    $('leave-groups').textContent = canReturn ? '返回结果' : '退出程序';
    selected.clear();
    for (const group of data.selected) selected.add(group.id);
    $('group-search').value = '';
    setRange('sent', {from:data.sent_from, to:data.sent_to});
    $('group-error').hidden = true;
  }
  const next = data.groups;
  const state = data.group_list_state || (next.length ? 'ready' : 'empty');
  const notice = data.notice || '';
  const listChanged = groups.length !== next.length ||
    next.some((group, i) => group.id !== groups[i].id || group.name !== groups[i].name);
  if (opening || listChanged || state !== groupListState || notice !== groupNotice) {
    groups = next;
    groupListState = state;
    groupNotice = notice;
    if (state === 'ready') {
      const available = new Set(groups.map(group => group.id));
      for (const id of selected) if (!available.has(id)) selected.delete(id);
    }
    renderGroups();
  }
  if (opening) groupsDialog.showModal();
}

function selectionCount() {
  $('selected-count').textContent = '已选 ' + selected.size + ' 个群';
  $('start-scan').disabled = !selected.size || selectedBusy || groupListState !== 'ready' || !!rangeError('sent');
  $('leave-groups').disabled = selectedBusy;
}

function groupCoverage(target, rows) {
  const labels = { waiting:'等待', reading:'读取中', available:'完成', limited:'已达本次读取上限', partial:'QQ 暂未提供更早的消息', failed:'读取失败', latest:'已更新', stopped:'已停止' };
  $(target).replaceChildren(...rows.map(row => {
    const li = create('li');
    const dates = row.oldest ? '，' + row.oldest.slice(0,10) + ' 至 ' + row.newest.slice(0,10) : '';
    const media = row.images || row.attachments ? '，含 ' + row.images + ' 条图片、' + row.attachments + ' 条附件或转发' : '';
    li.append(create('strong', row.name), create('span', (labels[row.state] || row.state) + ' / ' + row.total + ' 条' + dates + media, 'quiet'));
    return li;
  }));
}

function rangeValues(prefix) {
  const custom = $(prefix+'-mode').value === 'range';
  return {custom, from:custom ? $(prefix+'-from').value : '', to:custom ? $(prefix+'-to').value : ''};
}

function rangeError(prefix) {
  const {custom, from, to} = rangeValues(prefix);
  if (!custom) return '';
  if (['from','to'].some(id => $(prefix+'-'+id).validity.badInput)) return '请填写完整的日期。';
  if (from && to && from > to) return '开始日期应早于或等于结束日期。';
  return '';
}

function showRange(prefix) {
  const {custom} = rangeValues(prefix);
  $(prefix+'-fields').hidden = !custom;
  const message = rangeError(prefix);
  $(prefix+'-error').textContent = message;
  $(prefix+'-error').hidden = !message;
}

function setRange(prefix, range) {
  $(prefix+'-mode').value = range.custom || range.from || range.to ? 'range' : 'all';
  $(prefix+'-from').value = range.from || '';
  $(prefix+'-to').value = range.to || '';
  showRange(prefix);
}

function formatDate(date) {
  const format = value => value.includes('T') ? displayTime.format(new Date(value)) : value.replaceAll('-', '/');
  const value = format(date.value) + (date.end_value ? ' 至 ' + format(date.end_value) : '');
  return date.label + ' ' + value + (date.uncertain ? '（请核对）' : '');
}

function relevantDates(item, from, to) {
  if (!from && !to) return item.dates;
  let candidates;
  if (item.section === 'competition') candidates = item.dates.filter(d => d.label.includes('截止'));
  else {
    candidates = item.dates.filter(d => d.label === '日程时间');
    if (!candidates.length) candidates = item.dates.filter(d => ['截止时间','交作品截止'].includes(d.label));
  }
  return candidates.filter(d => (!to || d.value.slice(0,10) <= to) &&
    (!from || (d.end_value || d.value).slice(0,10) >= from));
}

function timestamp(value, endOfDay = false) {
  if (value.includes('T')) return Date.parse(value);
  const midnight = Date.parse(value + 'T00:00:00+08:00');
  return endOfDay ? midnight + 86400000 : midnight;
}

function endsAt(date) {
  return timestamp(date.end_value || date.value, true);
}

function isExpired(item, now) {
  return item.dates.length > 0 && item.dates.every(date => endsAt(date) <= now);
}

function compareDates(a, b, now) {
  if (!a || !b) return Number(!a) - Number(!b);
  const endA = endsAt(a), endB = endsAt(b);
  const pastA = endA <= now, pastB = endB <= now;
  if (pastA !== pastB) return Number(pastA) - Number(pastB);
  if (pastA) return endB - endA;
  return Math.max(timestamp(a.value), now) - Math.max(timestamp(b.value), now);
}

function closestDate(dates, now) {
  return dates.reduce((best, date) => compareDates(date, best, now) < 0 ? date : best, undefined);
}

function byClosestDate(now, shownDates) {
  return (a,b) => compareDates(shownDates.get(a.id), shownDates.get(b.id), now) || b.sent.localeCompare(a.sent);
}

function details(item) {
  $('detail').dataset.noticeId = item.id;
  $('detail-expired').hidden = !isExpired(item, Date.now());
  $('detail-title').textContent = item.title;
  $('detail-source').textContent = item.groups.join(' / ') + '　' + displayTime.format(new Date(item.sent));
  $('detail-dates').replaceChildren(...(item.dates.length ? item.dates.map(date =>
    create('li', formatDate(date))
  ) : [create('li', '暂未找到时间')]));
  $('detail-text').textContent = item.text;
  $('detail').showModal();
}

function feedback(message) {
  $('decision-feedback').textContent = message;
  $('decision-feedback').hidden = !message;
}

async function refreshResults(revision) {
  const request = ++latestResultRequest;
  const current = await api('results');
  if (request !== latestResultRequest || stage !== 'results') return;
  results = current;
  resultsLoaded = true;
  lastRevision = revision;
  renderResults();
}

async function decide(item, value) {
  if (saving.has(item.id) || item.decision === value) return;
  saving.add(item.id);
  renderResults();
  try {
    const response = await api('results/' + item.id + '/decision', {value,expected:item.decision});
    // Any results request already in flight may predate this change.
    latestResultRequest++;
    const latest = results.find(row => row.id === item.id);
    if (latest) latest.decision = response.decision;
    lastRevision = -1;
    const message = {dismissed:'已放弃',confirmed:'已确认',incomplete:'已标为信息不全'};
    feedback(message[value] + '：' + item.title);
  } catch (error) {
    lastRevision = -1;
    feedback(error.message);
  } finally {
    saving.delete(item.id);
    renderResults();
  }
}

function noticeCard(item, date, now, showKind = false) {
  const card = create('article', undefined, 'card surface');
  const heading = create('h3');
  const title = create('button', item.title, 'notice-title');
  title.type = 'button';
  title.addEventListener('click', () => details(item));
  heading.append(title);
  if (isExpired(item,now)) heading.append(create('span', '已过期', 'expired'));
  const badges = create('div', undefined, 'pills');
  if (showKind) badges.append(create('span', item.section === 'competition' ? '比赛' : '日程', 'pill'));
  badges.append(create('span', date ? formatDate(date) : '暂未找到时间', date && !date.uncertain ? 'pill' : 'pill pending'));
  if (item.decision === 'incomplete') badges.append(create('span', '信息不全', 'pill pending'));
  if (item.online) badges.append(create('span', '线上提交', 'pill positive'));
  if (item.ai) badges.append(create('span', '提到 AI', 'pill positive'));
  const source = create('p', item.groups.join(' / '), 'source quiet');
  const actions = create('div', undefined, 'notice-actions');
  for (const [label, value] of [['放弃','dismissed'],['确认','confirmed'],['信息不全','incomplete']]) {
    const button = create('button', label, 'secondary');
    button.type = 'button';
    button.disabled = saving.has(item.id) || item.decision === value;
    button.addEventListener('click', () => decide(item,value));
    actions.append(button);
  }
  card.append(heading,badges,source,actions);
  return card;
}

function planRow(item, date, now, day) {
  const row = create('li');
  const kind = item.section === 'competition' ? '比赛' : '日程';
  const title = create('button', item.title, 'notice-title');
  title.type = 'button';
  title.addEventListener('click', () => details(item));
  const heading = create('div', undefined, 'plan-heading');
  heading.append(title);
  const expired = isExpired(item,now);
  if (expired) heading.append(create('span', '已过期', 'expired'));
  const timing = date && !expired && date.value.slice(0,10) <= day ? '今天　' : '';
  row.append(create('span', kind, 'plan-kind ' + item.section), heading,
    create('span', date ? timing + formatDate(date) : '日期待定', 'plan-date'));
  return row;
}

function renderPlan(confirmed, pending, now, day) {
  const dates = new Map(confirmed.map(item => [item.id, closestDate(item.dates,now)]));
  confirmed.sort(byClosestDate(now,dates));
  $('plan-count').textContent = '共 ' + confirmed.length + ' 条';
  $('plan-list').replaceChildren(...confirmed.map(item => planRow(item,dates.get(item.id),now,day)));
  $('plan-list').hidden = !confirmed.length;
  $('plan-empty').hidden = !!confirmed.length;
  $('pending-reminder').hidden = !pending.length;
  if (!pending.length) $('pending-reminder').open = false;
  const incomplete = pending.filter(item => item.decision === 'incomplete').length;
  $('pending-count').textContent = '还有 ' + pending.length + ' 条未确认' +
    (incomplete ? '，其中 ' + incomplete + ' 条信息不全' : '');
  const rows = $('pending-reminder').open ? pending.map(item => noticeCard(item,closestDate(item.dates,now),now,true)) : [];
  $('pending-cards').replaceChildren(...rows);
}

function showPlan(open) {
  $('review-view').hidden = open;
  $('plan-view').hidden = !open;
  if (!open) {
    $('pending-reminder').open = false;
    $('pending-cards').replaceChildren();
  }
}

function switchResultView(open) {
  history.replaceState({...history.state, confirmedPlan:open}, '');
  showPlan(open);
  renderResults();
  $(open ? 'plan-title' : 'finish-review').focus();
}

function renderResults() {
  const now = renderedAt = Date.now();
  const day = shanghaiDay.format(now);
  nextDateChange = timestamp(day,true);
  for (const item of results) {
    for (const date of item.dates) {
      const end = endsAt(date);
      if (end > now && end < nextDateChange) nextDateChange = end;
    }
  }
  if ($('detail').open) {
    const item = results.find(row => row.id === $('detail').dataset.noticeId);
    $('detail-expired').hidden = !item || !isExpired(item,now);
  }
  const chosen = results.filter(item => item.decision === 'confirmed');
  const remaining = results.filter(item => item.decision === 'pending' || item.decision === 'incomplete');
  $('finish-review').disabled = !resultsLoaded || saving.size > 0;
  $('selection-status').textContent = resultsLoaded ? '已选 ' + chosen.length + ' 条' +
    (remaining.length ? '，还有 ' + remaining.length + ' 条未确认' : '') : '';
  if (!$('plan-view').hidden) {
    if (resultsLoaded) renderPlan(chosen,remaining,now,day);
    return;
  }
  const tokens = $('search').value.trim().normalize('NFKC').toLowerCase().split(/\s+/).filter(Boolean);
  const isCompetition = activeArea === 'competition';
  const showOnline = isCompetition && $('online').checked;
  const showAi = isCompetition && $('ai').checked;
  const inArea = results.filter(item => item.section === activeArea && item.decision !== 'dismissed');
  const {from,to} = rangeValues('event');
  const invalidRange = rangeError('event');
  const shownDates = new Map();
  const visible = inArea.filter(item => {
    if (invalidRange) return false;
    if ((showOnline && !item.online) || (showAi && !item.ai)) return false;
    const dates = relevantDates(item, from, to);
    if ((from || to) && !dates.length) return false;
    shownDates.set(item.id, closestDate(dates,now));
    const haystack = [item.title, item.text, ...item.groups].join(' ').normalize('NFKC').toLowerCase();
    return tokens.every(token => haystack.includes(token));
  });
  const dateOrder = byClosestDate(now,shownDates);
  const confirmed = visible.filter(item => item.decision === 'confirmed').sort(dateOrder);
  const pending = visible.filter(item => item.decision !== 'confirmed').sort(dateOrder);
  const lists = [
    ['confirmed-list','confirmed-cards',confirmed],
    ['review-list','review-cards',pending],
  ];
  for (const [section, cards, rows] of lists) {
    $(section).hidden = !rows.length;
    $(cards).replaceChildren(...rows.map(item => noticeCard(item,shownDates.get(item.id),now)));
  }
  $('no-notices').hidden = !!visible.length || !!invalidRange;
  const area = isCompetition ? '比赛' : '日程';
  $('no-notices').textContent = inArea.length ? '没有符合所选条件的通知。' : '暂时没有可显示的' + area + '通知。';
}

function chooseArea(area) {
  activeArea = area;
  $('event-label').textContent = area === 'competition' ? '比赛截止日期' : '活动日期';
  setRange('event',areaDates[area]);
  for (const name of ['competition','schedule']) $('tab-' + name).setAttribute('aria-pressed',String(name === area));
  $('competition-filters').hidden = area !== 'competition';
  feedback('');
  renderResults();
}

function setStage(next) {
  if (stage === next) return;
  stage = next;
  $('login').hidden = !['starting','login'].includes(stage);
  $('scanning').hidden = stage !== 'scan';
  $('results').hidden = stage !== 'results';
  const step = stage === 'groups' ? 'groups' : ['scan','results'].includes(stage) ? 'results' : 'login';
  for (const name of ['login','groups','results']) {
    if (step === name) $('step-' + name).setAttribute('aria-current','step');
    else $('step-' + name).removeAttribute('aria-current');
  }
  if (stage !== 'groups' && groupsDialog.open) groupsDialog.close();
  if (stage === 'results') {
    resultsLoaded = false;
    $('finish-review').disabled = true;
    $('selection-status').textContent = '';
    showPlan(history.state?.confirmedPlan === true);
    lastRevision = -1;
    $($('plan-view').hidden ? 'results-title' : 'plan-title').focus();
  } else if (history.state?.confirmedPlan) {
    history.replaceState({...history.state, confirmedPlan:false}, '');
    showPlan(false);
  }
}

async function poll() {
  if (stopped) return;
  try {
    const data = await api('status');
    const changed = stage !== data.stage;
    setStage(data.stage);
    alert(['scan','results','error'].includes(stage) ? data.notice : '');
    if (stage === 'login' || stage === 'starting') {
      $('login-status').textContent = data.notice || '登录后会弹出群聊列表。';
      $('refresh').hidden = stage !== 'login';
      $('qr-loading').hidden = data.qr;
      $('qr').hidden = !data.qr;
      if (data.qr && Date.now() - lastQr > 2100) {
        lastQr = Date.now();
        const image = new Image();
        image.onload = () => { if (stage === 'login') $('qr').src = image.src; };
        image.src = '/api/qr.png?t=' + lastQr;
      }
    }
    if (stage === 'groups' && !$('qq-view').hidden) {
      if (groupPollFailed) $('group-error').hidden = true;
      groupPollFailed = false;
      updateGroupPicker(data);
    }
    coverage = data.coverage;
    if (stage === 'scan') {
      const done = coverage.filter(row => !['waiting','reading'].includes(row.state)).length;
      $('scan-description').textContent = '已处理 ' + done + ' / ' + coverage.length + ' 个群';
      $('progress').max = Math.max(coverage.length,1);
      $('progress').value = done;
      groupCoverage('scan-groups', coverage);
    }
    if (stage === 'results') {
      const failed = coverage.filter(row => row.state === 'failed').length;
      const from = data.sent_from, to = data.sent_to;
      const sentRange = from && to ? (from === to ? from : from + ' 至 ' + to)
        : from ? from + ' 起' : to ? '截至 ' + to : '';
      $('result-status').textContent = '已读取 ' + coverage.reduce((n,row) => n + row.total,0) + ' 条群消息' +
        (sentRange ? '（发送日期：' + sentRange + '）' : '') +
        (failed ? '，' + failed + ' 个群读取失败' : '');
      groupCoverage('result-groups', coverage);
      if (lastRevision !== data.result_revision || changed) await refreshResults(data.result_revision);
      else if (resultsLoaded && (Date.now() >= nextDateChange || Date.now() < renderedAt)) renderResults();
    }
  } catch (error) {
    if (!stopped && groupsDialog.open) {
      groupPollFailed = true;
      $('group-error').textContent = '暂时连不上程序，正在重试。';
      $('group-error').hidden = false;
    } else if (!stopped) alert(error.message);
  } finally {
    if (!stopped) setTimeout(poll,1000);
  }
}

$('group-search').addEventListener('input', renderGroups);
$('finish-review').addEventListener('click', () => switchResultView(true));
$('back-to-review').addEventListener('click', () => switchResultView(false));
$('pending-reminder').addEventListener('toggle', () => {
  if (!$('plan-view').hidden && resultsLoaded) renderResults();
});
for (const prefix of ['sent','event']) {
  for (const field of ['mode','from','to']) {
    $(prefix+'-'+field).addEventListener(field === 'mode' ? 'change' : 'input', () => {
      if (field === 'mode' && $(prefix+'-mode').value === 'all') setRange(prefix,{});
      else showRange(prefix);
      if (prefix === 'sent') selectionCount();
      else {
        areaDates[activeArea] = rangeValues('event');
        renderResults();
      }
    });
  }
}
$('refresh-groups').addEventListener('click', async () => {
  if (refreshingGroups) return;
  refreshingGroups = true;
  $('refresh-groups').disabled = true;
  $('group-error').hidden = true;
  try {
    await api('groups/refresh', {});
  } catch (error) {
    $('group-error').textContent = error.message;
    $('group-error').hidden = false;
  } finally {
    refreshingGroups = false;
    $('refresh-groups').disabled = false;
  }
});
groupsDialog.addEventListener('cancel', event => {
  event.preventDefault();
  if (canReturn && !selectedBusy) leaveGroupPicker();
});
$('leave-groups').addEventListener('click', leaveGroupPicker);
$('group-form').addEventListener('submit', async event => {
  event.preventDefault();
  if ($('start-scan').disabled) return;
  selectedBusy = true;
  selectionCount();
  $('group-error').hidden = true;
  try {
    const {from,to} = rangeValues('sent');
    const selection = {group_ids:[...selected]};
    if (from) selection.sent_from = from;
    if (to) selection.sent_to = to;
    await api('select', selection);
    setStage('scan');
  } catch (error) {
    $('group-error').textContent = error.message;
    $('group-error').hidden = false;
  } finally {
    selectedBusy = false;
    selectionCount();
  }
});
$('refresh').addEventListener('click', async () => {
  $('refresh').disabled = true;
  try {
    await api('qr/refresh', {});
    lastQr = 0;
  } catch (error) { alert(error.message); }
  finally { $('refresh').disabled = false; }
});
$('change-groups').addEventListener('click', async () => {
  try {
    await api('change-groups', {});
    feedback('');
    setStage('groups');
  } catch (error) { alert(error.message); }
});
$('close-detail').addEventListener('click', () => $('detail').close());
for (const area of ['competition','schedule']) $('tab-' + area).addEventListener('click', () => chooseArea(area));
for (const id of ['search','online','ai']) $(id).addEventListener(id === 'search' ? 'input' : 'change', renderResults);
async function stopProgram() {
  await api('stop', {});
  stopped = true;
  setStage('stopped');
  $('stop').disabled = true;
  alert('程序已退出，可以关闭此页面。');
}

async function leaveGroupPicker() {
  if (selectedBusy) return;
  selectedBusy = true;
  selectionCount();
  try {
    if (canReturn) {
      await api('back-to-results', {});
      setStage('results');
    } else {
      await stopProgram();
    }
  } catch (error) {
    $('group-error').textContent = error.message;
    $('group-error').hidden = false;
  } finally {
    selectedBusy = false;
    selectionCount();
  }
}

$('stop').addEventListener('click',async () => {
  try { await stopProgram(); }
  catch (error) { alert(error.message); }
});
poll();
