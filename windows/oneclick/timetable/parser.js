'use strict';

const timetableParser = (() => {
  const dayNames = [...'一二三四五六日'];
  const fields = {
    name: ['课程名称', '课程名', '课程', '上课课程', '科目'],
    day: ['星期', '星期几', '周几', '上课星期', '上课周几'],
    periods: ['节次', '上课节次', '上课节数', '节数'],
    when: ['上课时间', '时间安排', '上课安排', '教学安排'],
    weeks: ['周次', '上课周次', '上课周'],
    room: ['教室', '地点', '上课地点', '上课教室'],
    teacher: ['教师', '任课教师', '授课教师', '老师'],
  };
  const normalized = value => String(value ?? '').normalize('NFKC').trim();
  const rangeText = value => normalized(value).replace(/[—–－~～至到]/g, '-');
  const fieldName = value => normalized(value).replace(/\s/g, '');

  function weekday(value, numeric = true) {
    const text = normalized(value);
    if (numeric && /^[1-7]$/.test(text)) return Number(text);
    const match = /(?:星期|礼拜|周)([一二三四五六日天1-7])/.exec(text);
    if (!match) return 0;
    return Number(match[1]) || dayNames.indexOf(match[1] === '天' ? '日' : match[1]) + 1;
  }

  function periods(value) {
    const text = rangeText(value).replace(/\s/g, '');
    const match = /(?:第)?(\d{1,2}(?:[-,、]\d{1,2})*)节(?!次)/.exec(text) ||
      /^(?:第)?(\d{1,2}(?:[-,、]\d{1,2})*)$/.exec(text);
    if (!match) return null;
    const token = match[1];
    const values = token.split(/[-,、]/).map(Number);
    if (token.includes('-') ? values.length !== 2 : values.some((value,index) => value !== values[0]+index)) return null;
    const start = values[0];
    const end = values.at(-1);
    return start >= 1 && start <= end && end <= 30 ? {start,end} : null;
  }

  function weeks(value) {
    const text = rangeText(value).replace(/(?:上课周次|周次)\s*[:：]?/g, '').replace(/\s/g, '');
    if (!text) return null;
    const result = new Set();
    for (const part of text.split(/[,、;，；]+/).filter(Boolean)) {
      const token = part.replace(/\(周\)|周|第|[(){}\[\]]/g, '');
      const match = /^(\d{1,2})(?:-(\d{1,2}))?([单双])?$/.exec(token);
      if (!match) return null;
      const first = Number(match[1]);
      const last = Number(match[2] || match[1]);
      if (first < 1 || last > 53 || last < first) return null;
      for (let week = first; week <= last; week++) {
        if (!match[3] || week % 2 === Number(match[3] === '单')) result.add(week);
      }
    }
    return result.size ? [...result].sort((a,b) => a-b) : null;
  }

  function embeddedWeeks(value) {
    return [...rangeText(value).matchAll(/(?:第)?\d{1,2}(?:\s*周?\s*-\s*(?:第)?\d{1,2})?(?:\s*周|\(周\))(?:\s*(?:\([单双](?:周)?\)|[单双]周))?/g)]
      .map(match => match[0]).join(',');
  }

  function findHeader(rows) {
    for (let index = 0; index < Math.min(rows.length, 35); index++) {
      const cells = rows[index];
      const labels = cells.map(fieldName);
      const columns = Object.fromEntries(Object.entries(fields).map(([field,names]) =>
        [field, labels.findIndex(label => names.includes(label))]));
      if (columns.name >= 0 && ((columns.day >= 0 && columns.periods >= 0) || columns.when >= 0)) {
        return {index, columns};
      }
      const days = labels.map(label => /^(?:星期|礼拜|周)[一二三四五六日天1-7]$/.test(label) ? weekday(label, false) : 0);
      const first = days.findIndex(Boolean);
      const count = new Set(days.filter(Boolean)).size;
      if (first > 0 && count >= 3) return {index, days, first};
    }
    return null;
  }

  function fromColumns(rows, header) {
    const entries = [];
    let skipped = 0;
    const field = (row, name) => normalized(row[header.columns[name]]);
    for (const row of rows.slice(header.index + 1)) {
      const name = field(row, 'name');
      if (!name) continue;
      const when = field(row, 'when');
      const dayValue = field(row, 'day');
      const periodValue = field(row, 'periods');
      const chunks = !dayValue && !periodValue ? when.split(/[;；\n]+/).map(x=>x.trim()).filter(Boolean) : [];
      const schedules = chunks.length > 1 && chunks.every(chunk => weekday(chunk,false) && periods(chunk)) ? chunks : [when];
      let found = false;
      for (const schedule of schedules) {
        const day = weekday(dayValue) || weekday(schedule, false);
        const range = periods(periodValue) || periods(schedule);
        if (!day || !range) continue;
        const weekText = field(row, 'weeks') || embeddedWeeks(schedule);
        entries.push({name,day,...range,weeks:weeks(weekText),weekText,room:field(row,'room'),
          teacher:field(row,'teacher'),detail:schedule});
        found = true;
      }
      if (!found) skipped++;
    }
    return {entries,skipped};
  }

  function gridEntries(rows, header, merges) {
    const entries = [];
    let skipped = 0;
    const rowPeriods = index => (rows[index] || []).slice(0,header.first).map(periods).find(Boolean);
    for (let row = header.index + 1; row < rows.length; row++) {
      const range = rowPeriods(row);
      for (let col = header.first; col < header.days.length; col++) {
        const day = header.days[col];
        const cell = normalized(rows[row][col]).replace(/<br\s*\/?>/gi, '\n');
        if (!day || /^(?:-|无|空)?$/.test(cell)) continue;
        const merge = merges.find(item => item.s.r === row && item.s.c === col);
        if (!range || (merge && merge.e.c !== col)) {
          skipped++;
          continue;
        }
        const end = Math.max(range.end, rowPeriods(merge?.e.r)?.end || 0);
        for (const block of cell.split(/\n\s*\n|\n\s*-{3,}\s*\n/).filter(Boolean)) {
          const lines = block.split(/\n/).map(line => line.trim()).filter(Boolean);
          const [first, ...details] = lines;
          const inline = first && /\s+\{[^}]*|\s*\{\s*第?\d/.exec(first);
          const name = first?.slice(0, inline ? inline.index : first.length)
            .replace(/^(?:课程名称|课程名|课程)\s*:\s*/, '').trim();
          if (!name || /^[\d\s,:-]+$/.test(name) || /^(?:备注|说明|上课地点)\s*:/.test(name)) {
            skipped++;
            continue;
          }
          const weekText = embeddedWeeks(block);
          const tagged = pattern => details.map(line => line.match(pattern)?.[1]).find(Boolean) || '';
          const room = tagged(/^(?:上课地点|上课教室|地点|教室)\s*:\s*(.+)$/) ||
            details.find(line => /(?:教学楼|实验室|教室|\d{3}室)|^[A-Z]\s*\d{3,4}$/i.test(line)) || '';
          const teacher = tagged(/^(?:任课教师|授课教师|教师|老师)\s*:\s*(.+)$/) ||
            details.find(line => /老师$/.test(line)) || '';
          entries.push({name,day,start:range.start,end,weeks:weeks(weekText),weekText,room,teacher,
            detail:[inline ? first.slice(inline.index).trim() : '', ...details].filter(Boolean).join('\n')});
        }
      }
    }
    return {entries,skipped};
  }

  function unique(entries) {
    const seen = new Set();
    return entries.filter(item => {
      const key = JSON.stringify([item.name,item.day,item.start,item.end,item.weeks,item.weekText,item.room,item.teacher]);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    }).sort((left,right) => left.day-right.day || left.start-right.start || left.end-right.end ||
      left.name.localeCompare(right.name, 'zh-CN'));
  }

  function read(workbook, xlsx) {
    const candidates = [];
    for (const name of workbook.SheetNames) {
      const sheet = workbook.Sheets[name];
      if (!sheet || !sheet['!ref']) continue;
      const bounds = xlsx.utils.decode_range(sheet['!ref']);
      if (bounds.s.r >= 512 || bounds.s.c >= 64) continue;
      bounds.e.r = Math.min(bounds.e.r,511);
      bounds.e.c = Math.min(bounds.e.c,63);
      const rows = xlsx.utils.sheet_to_json(sheet,{header:1,defval:'',raw:false,range:bounds});
      const header = findHeader(rows);
      if (!header) continue;
      const merges = (sheet['!merges'] || []).map(({s,e}) => ({
        s:{r:s.r-bounds.s.r,c:s.c-bounds.s.c}, e:{r:e.r-bounds.s.r,c:e.c-bounds.s.c},
      }));
      const result = header.columns ? fromColumns(rows,header) : gridEntries(rows,header,merges);
      if (result.entries.length) candidates.push({name,...result,entries:unique(result.entries)});
    }
    return candidates;
  }

  return {read};
})();
