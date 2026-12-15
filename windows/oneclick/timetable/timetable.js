'use strict';

(() => {
  const $ = id => document.getElementById(id);
  const choose = $('course-import');
  const fileInput = $('course-file');
  const weekPicker = $('course-week');
  const sheetPicker = $('course-sheet');
  const label = $('course-message');
  const saveButton = $('course-save');
  const weekdays = ['星期一','星期二','星期三','星期四','星期五','星期六','星期日'];
  const MAX_FILE = 8 * 1024 * 1024;
  const MAX_STATE = 256 * 1024;
  let stored = null;
  let preview = null;
  let busy = true;
  let sheet = 0;
  let messageId = 0;
  const requests = new Map();

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function status(message, error = false) {
    label.hidden = !message;
    label.textContent = message;
    label.classList.toggle('error', error);
  }

  function dataRequest(schoolqq, value) {
    return new Promise((resolve,reject) => {
      const id = 'timetable-' + ++messageId;
      const timer = setTimeout(() => {
        requests.delete(id);
        reject(new Error('课表存储暂时不可用，请重新打开课程表。'));
      }, 6000);
      requests.set(id, {resolve,reject,timer});
      parent.postMessage({schoolqq,id,value}, '*');
    });
  }

  window.addEventListener('message', event => {
    const message = event.data;
    if (event.source !== parent || message?.schoolqq !== 'result') return;
    const request = requests.get(message.id);
    if (!request) return;
    requests.delete(message.id);
    clearTimeout(request.timer);
    if (message.error) request.reject(new Error(message.error));
    else request.resolve(message.value);
  });

  function lesson(item) {
    const card = node('article', undefined, 'lesson');
    const name = node('h3', item.name);
    const time = item.start === item.end ? `第 ${item.start} 节` : `第 ${item.start}–${item.end} 节`;
    const weeks = item.weekText || '未注明周次';
    card.append(name,node('p', time + '　' + weeks));
    if (item.room || item.teacher) card.append(node('p', [item.room,item.teacher].filter(Boolean).join('　'), 'muted'));
    if (item.detail) {
      const details = node('details');
      details.append(node('summary','课表原文'),node('p',item.detail));
      card.append(details);
    }
    return card;
  }

  function render() {
    const candidate = preview?.sheets[sheet];
    const entries = candidate?.entries || stored?.entries || [];
    $('course-preview').hidden = !candidate;
    $('course-summary').textContent = stored ? `已保存 ${stored.entries.length} 条课程` : '导入教务课表';
    $('course-source').textContent = stored?.source || '选择教务系统导出的 Excel 文件（.xls 或 .xlsx）。';
    if (candidate) {
      $('preview-total').textContent = `识别到 ${candidate.entries.length} 条课程${stored ? '，重新保存会替换当前课表。' : '，请核对星期、节次和周次。'}`;
      $('preview-warning').hidden = candidate.skipped === 0;
      $('preview-warning').textContent = `有 ${candidate.skipped} 处未能识别，请对照原文件。`;
      $('course-sheet-label').hidden = preview.sheets.length < 2;
    }
    choose.disabled = saveButton.disabled = $('course-cancel').disabled = busy;
    $('course-filters').hidden = !entries.length;
    const selected = weekPicker.value || 'all';
    const weeks = [...new Set(entries.flatMap(item => item.weeks || []))].sort((a,b)=>a-b);
    weekPicker.replaceChildren(new Option('全部周次','all'),...weeks.map(week => new Option('第 ' + week + ' 周', week)));
    weekPicker.value = weeks.includes(Number(selected)) ? selected : 'all';
    const visible = weekPicker.value === 'all' ? entries : entries.filter(item => item.weeks?.includes(Number(weekPicker.value)));
    $('course-empty').hidden = visible.length > 0;
    $('course-empty').textContent = entries.length ? '该周没有明确排定的课程。' : '导入后可以按星期和周次查看。';
    const days = weekdays.map((day,index) => {
      const courses = visible.filter(item => item.day === index+1);
      if (!courses.length) return null;
      const section = node('section', undefined, 'day');
      section.append(node('h2',day),...courses.map(lesson));
      return section;
    }).filter(Boolean);
    $('course-days').replaceChildren(...days);
  }

  choose.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', async () => {
    const file = fileInput.files[0];
    fileInput.value = '';
    if (!file || busy) return;
    busy = true;
    preview = null;
    status('正在读取课表…');
    render();
    try {
      if (!/\.xlsx?$/i.test(file.name) || file.size > MAX_FILE) {
        throw new Error('请选择 8 MB 以内的 .xls 或 .xlsx 文件。');
      }
      const workbook = XLSX.read(await file.arrayBuffer(), {type:'array',sheetRows:512,cellFormula:false,cellHTML:false});
      const sheets = timetableParser.read(workbook, XLSX);
      if (!sheets.length) throw new Error('没找到能识别的课表。请选择含星期、节次和课程名称的教务导出文件。');
      preview = {file:file.name,sheets};
      sheet = 0;
      sheetPicker.replaceChildren(...sheets.map((item,index) => new Option(item.name,index)));
      weekPicker.value = 'all';
      status('');
    } catch (error) {
      const fallback = '读取失败，请重新从教务系统导出 Excel。';
      status(/[\u4e00-\u9fff]/.test(error.message || '') ? error.message : fallback, true);
    } finally {
      busy = false;
      render();
    }
  });

  sheetPicker.addEventListener('change', () => {
    sheet = Number(sheetPicker.value);
    weekPicker.value = 'all';
    render();
  });
  weekPicker.addEventListener('change', render);
  $('course-cancel').addEventListener('click', () => {
    preview = null;
    weekPicker.value = 'all';
    status('');
    render();
  });
  saveButton.addEventListener('click', async () => {
    if (busy || !preview) return;
    const candidate = preview.sheets[sheet];
    const newState = {version:1,source:preview.file,entries:candidate.entries};
    if (new TextEncoder().encode(JSON.stringify(newState)).length > MAX_STATE) {
      status('课程太多，无法存入班讯。请导出单个班级或学期的课表。', true);
      return;
    }
    busy = true;
    render();
    try {
      await dataRequest('save', newState);
      stored = newState;
      preview = null;
      status('课表已保存。');
    } catch (error) {
      status(error.message, true);
    } finally {
      busy = false;
      render();
    }
  });

  dataRequest('read').then(state => {
    if (state?.version === 1 && Array.isArray(state.entries)) stored = state;
  }).catch(error => status(error.message, true)).finally(() => {
    busy = false;
    render();
  });
})();
