import {$, create} from './browser.js';
import {byClosestDate, closestDate, formatDate, isExpired} from './notice-dates.js';

const weekdays = ['一', '二', '三', '四', '五', '六', '日'];
const timeFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone:'Asia/Shanghai', hour:'2-digit', minute:'2-digit', hourCycle:'h23',
});
let selectedDay = '';
let today = '';

function weekOf(day) {
  // Arithmetic on ISO dates avoids shifting the week in other browser time zones.
  const date = new Date(day);
  date.setUTCDate(date.getUTCDate() - (date.getUTCDay() + 6) % 7);
  return weekdays.map(label => {
    const value = date.toISOString().slice(0,10);
    date.setUTCDate(date.getUTCDate() + 1);
    return {label,value};
  });
}

function appointments(confirmed, day, now) {
  const dates = new Map();
  for (const item of confirmed) {
    const matches = item.dates.filter(date =>
      date.value.slice(0,10) <= day && (date.end_value || date.value).slice(0,10) >= day);
    if (matches.length) dates.set(item.id, closestDate({dates:matches},now));
  }
  return confirmed.filter(item => dates.has(item.id)).sort(byClosestDate(now,dates))
    .map(item => ({item,date:dates.get(item.id)}));
}

function eventButton({item,date}, openDetail) {
  const button = create('button', undefined, 'home-event ' + item.section);
  const timed = date.value.includes('T') && date.value.startsWith(selectedDay);
  const time = timed ? timeFormat.format(new Date(date.value)) : date.end_value ? '跨天' : '当天';
  const detail = create('span', item.title);
  const kind = item.section === 'competition' ? '比赛' : '日程';
  const description = date.end_value || date.uncertain ? formatDate(date) : date.label;
  detail.append(create('small',description === '日程时间' ? item.groups.join(' / ') : kind + '　' + description));
  button.append(create('strong',time),detail);
  if (isExpired(item,Date.now())) button.append(create('span','已过期','expired'));
  button.addEventListener('click', () => openDetail(item));
  return button;
}

export function updateAgenda(confirmed, pending, stage, day, openDetail) {
  const now = Date.now();
  if (today !== day) today = selectedDay = day;
  const ready = stage === 'results';
  const schedule = pending.filter(item => item.section === 'schedule').length;
  const competition = pending.length - schedule;
  $('competition-count').textContent = ready ? `${competition} 条待确认` : '查看比赛通知';
  $('schedule-count').textContent = ready ? `${schedule} 条待确认` : '查看日常安排';
  const review = $('home-review');
  review.dataset.area = !competition && (schedule || confirmed[0]?.section === 'schedule') ? 'schedule' : 'competition';
  const stageLabels = {login:'扫码查看群通知',groups:'选择群聊',scan:'查看检索进度',error:'查看连接状态'};
  review.textContent = pending.length ? `处理 ${pending.length} 条通知` : stageLabels[stage] || '查看群通知';
  review.disabled = stage === 'stopped';
  const weekRow = $('home-week');
  const week = weekOf(day);
  function chooseDay(entry) {
    selectedDay = entry.value;
    const [,month,date] = selectedDay.split('-').map(Number);
    $('home-date').textContent = `${month} 月 ${date} 日　星期${entry.label}`;
    $('home-title').textContent = selectedDay === today ? '今天的安排' : '当天的安排';
    for (const button of weekRow.children) {
      button.setAttribute('aria-pressed',String(button.dataset.day === selectedDay));
    }
    const list = $('home-events');
    list.replaceChildren(...entry.events.map(row => eventButton(row,openDetail)));
    if (!entry.events.length) {
      const empty = ready ? '当天暂无已确认的安排' : '确认比赛和日程后，安排会显示在这里';
      list.append(create('p',empty,'quiet'));
    }
  }
  const focusDay = weekRow.contains(document.activeElement) && document.activeElement.dataset.day;
  weekRow.replaceChildren(...week.map(entry => {
    const button = create('button');
    entry.events = appointments(confirmed,entry.value,now);
    const [year,month,date] = entry.value.split('-').map(Number);
    button.dataset.day = entry.value;
    button.classList.toggle('has-events',entry.events.length > 0);
    button.setAttribute('aria-label',`${year} 年 ${month} 月 ${date} 日，${entry.events.length} 项安排`);
    button.append(create('span',entry.label),create('strong',date));
    button.addEventListener('click', () => chooseDay(entry));
    return button;
  }));
  chooseDay(week.find(entry => entry.value === selectedDay));
  if (focusDay) weekRow.querySelector(`[data-day="${focusDay}"]`)?.focus({preventScroll:true});
}
