export const displayTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

export function formatDate(date) {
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

export function isExpired(item, now) {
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

export function closestDate(item, now, from = '', to = '') {
  return relevantDates(item, from, to).reduce((best, date) => compareDates(date, best, now) < 0 ? date : best, undefined);
}

export function byClosestDate(now, shownDates) {
  return (a,b) => compareDates(shownDates.get(a.id), shownDates.get(b.id), now) || b.sent.localeCompare(a.sent);
}

export function nextNoticeChange(items, now, day) {
  let nextDateChange = timestamp(day,true);
  for (const item of items) {
    for (const date of item.dates) {
      const end = endsAt(date);
      if (end > now && end < nextDateChange) nextDateChange = end;
    }
  }
  return nextDateChange;
}
