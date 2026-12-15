import {$, api, create} from './browser.js';
import {displayTime, formatDate, isExpired, closestDate, byClosestDate, nextNoticeChange} from './notice-dates.js';

const dateInShanghai = new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Shanghai'});
const decisions = [['放弃','dismissed'], ['确认','confirmed'], ['信息不全','incomplete']];
const tabs = [...document.querySelectorAll('.phone-tabs button')];
let selected = 'all';
let items = [];
let revision = -1;
let expiresAt = 0;
let request = 0;
let haveResults = false;
let connected = false;
let busy = false;
let polling = true;

function connection(label, ready) {
  const status = $('sync-status');
  status.textContent = label;
  status.className = 'pill ' + (ready ? 'positive' : 'pending');
}

function waiting(title, help) {
  $('phone-waiting-title').textContent = title;
  $('phone-waiting-help').textContent = help;
}

function details(item) {
  $('phone-detail-title').textContent = item.title;
  $('phone-detail-source').textContent = item.groups.join(' / ') + '　' + displayTime.format(new Date(item.sent));
  $('phone-detail-dates').replaceChildren(...item.dates.map(date => create('li', formatDate(date))));
  $('phone-detail-text').textContent = item.text;
  $('phone-details').showModal();
}

function card(item, date, now) {
  const article = create('article', undefined, 'card surface');
  const heading = create('h3');
  const title = create('button', item.title, 'notice-title');
  title.type = 'button';
  title.addEventListener('click', () => details(item));
  heading.append(title);
  if (isExpired(item, now)) heading.append(create('span','已过期','expired'));
  const badges = create('div', undefined, 'pills');
  badges.append(create('span', item.section === 'competition' ? '比赛' : '日程', 'pill'),
    create('span', date ? formatDate(date) : '暂未找到时间', 'pill'));
  const state = {confirmed:'已确认', incomplete:'信息不全'}[item.decision];
  if (state) badges.append(create('span', state, 'pill ' + (item.decision === 'confirmed' ? 'positive' : 'pending')));
  const actions = create('div', undefined, 'notice-actions');
  for (const [label, value] of decisions) {
    const button = create('button', label, 'secondary');
    button.type = 'button';
    button.disabled = !connected || busy || item.decision === value;
    button.addEventListener('click', () => decide(item, value));
    actions.append(button);
  }
  article.append(heading, badges, create('p', item.groups.join(' / '), 'source quiet'), actions);
  return article;
}

function render() {
  $('phone-waiting').hidden = haveResults;
  $('phone-feed').hidden = !haveResults;
  const now = Date.now();
  expiresAt = nextNoticeChange(items, now, dateInShanghai.format(now));
  const visible = items.filter(item => item.decision !== 'dismissed' &&
    (selected === 'all' || selected === 'confirmed' && item.decision === 'confirmed' || selected === item.section));
  const dates = new Map(visible.map(item => [item.id, closestDate(item, now)]));
  $('phone-notices').replaceChildren(...visible.sort(byClosestDate(now, dates)).map(item => card(item, dates.get(item.id), now)));
  $('phone-empty').hidden = visible.length > 0;
}

async function sync() {
  const current = ++request;
  try {
    const response = await fetch('/api/notices?revision=' + revision);
    if (current !== request) return;
    if (response.status === 401) {
      polling = connected = haveResults = false;
      items = [];
      $('phone-details').close();
      connection('未连接', false);
      waiting('请重新连接电脑', '在电脑端点「连接手机」，再扫一次新码。');
      render();
      return;
    }
    if (!response.ok) throw Error('同步失败');
    const data = await response.json();
    if (current !== request) return;
    const ready = data.stage === 'results';
    const changed = !connected || ready !== haveResults || data.items !== null;
    connected = true;
    haveResults = ready;
    if (ready) {
      revision = data.revision;
      if (data.items !== null) items = data.items;
    } else {
      revision = -1;
      items = [];
      const title = data.stage === 'scan' ? '电脑正在查找通知' : '等待电脑端检索';
      waiting(title, '在电脑上登录 QQ、选群并开始检索，结果会自动显示在这里。');
    }
    connection('已连接', true);
    if (changed || Date.now() >= expiresAt) render();
  } catch {
    if (current !== request) return;
    const changed = connected || !haveResults;
    connected = false;
    connection('连接中断', false);
    waiting('暂时连不上电脑', '请检查 Wi-Fi 和电脑上的班讯。电脑重启班讯后请重新扫码。');
    if (changed) render();
  }
}

async function decide(item, value) {
  if (!connected || busy) return;
  busy = true;
  request++;
  $('phone-feedback').hidden = true;
  render();
  try {
    await api('notices/' + item.id + '/decision', {expected:item.decision,value});
  } catch (error) {
    $('phone-feedback').textContent = error.message;
    $('phone-feedback').hidden = false;
  } finally {
    busy = false;
    await sync();
    render();
  }
}

for (const tab of tabs) tab.addEventListener('click', () => {
  selected = tab.dataset.filter;
  for (const other of tabs) other.setAttribute('aria-pressed', String(other === tab));
  render();
});

async function poll() {
  if (!busy) await sync();
  if (polling) setTimeout(poll, 3000);
}

async function start() {
  const code = location.hash.slice(1);
  if (code) {
    history.replaceState(null, '', location.pathname);
    try {
      await api('pair', {code});
    } catch (error) {
      connection('未连接', false);
      waiting('连接码无法使用', error.message);
      return;
    }
  }
  poll();
}

start();
