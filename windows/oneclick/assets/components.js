import {$, create, api, workspaceMessage as message} from './browser.js';
import {openNotices, closeNotices} from './app.js';

(() => {
  const chooser = $('component-file');
  const manager = $('component-manager');
  const confirmation = $('component-confirm');
  let installed = [];
  const home = {screen:'home'};
  let screen = 'home';
  let active = null;
  let frame = null;

  function button(name, action, style = 'secondary') {
    const element = create('button',name,style);
    element.type = 'button';
    element.addEventListener('click', action);
    return element;
  }

  function show(route) {
    const component = route.screen === 'component' && installed.find(item => item.enabled && item.id === route.id);
    if (route.screen === 'component' && !component) route = home;
    if (screen === 'qq' && route.screen !== 'qq') closeNotices();
    screen = route.screen;
    $('component-home').hidden = screen !== 'home';
    $('qq-view').hidden = screen !== 'qq';
    manager.hidden = screen !== 'manager';
    $('component-view').hidden = screen !== 'component';
    $('back-page').hidden = screen === 'home';
    $('manage-components').hidden = screen !== 'home';
    if (frame && active?.id !== component?.id) {
      active = null;
      frame.remove();
      frame = null;
    }
    if (component && active?.id !== component.id) {
      active = component;
      const template = $('component-frame-template');
      frame = template.content.firstElementChild.cloneNode();
      $('component-title').textContent = component.name;
      frame.title = component.name;
      frame.src = '/components/' + component.id;
      template.after(frame);
    }
    message('');
    render();
    if (screen === 'qq') openNotices(route.area);
    else $({home:'home-title',manager:'manager-title',component:'component-title'}[screen]).focus();
  }

  function navigate(route) {
    history.pushState(route, '');
    show(route);
  }

  function open(item) {
    navigate({screen:'component',id:item.id});
  }

  async function tileSummary(item, summary) {
    try {
      const state = await api('components/' + item.id + '/state');
      if (item.id === 'pomodoro') {
        const minutes = Number.isInteger(state?.focus) ? state.focus : 25;
        summary.textContent = '专注 ' + minutes + ' 分钟';
      } else if (Array.isArray(state?.entries)) {
        summary.textContent = '已导入 ' + state.entries.length + ' 条课程';
      }
    } catch {
      // The component itself reports storage errors when opened.
    }
  }

  function render() {
    $('component-shortcuts').replaceChildren(...installed.filter(item => item.enabled).map(item => {
      const shortcut = button(undefined, () => open(item), 'module-tile');
      shortcut.setAttribute('aria-label',item.name);
      const timer = item.id === 'pomodoro';
      const known = item.builtin && (timer || item.id === 'schoolqq-timetable');
      const icon = create(known ? 'img' : 'span', undefined, 'tile-icon');
      icon.setAttribute('aria-hidden','true');
      if (known) icon.src = timer ? '/assets/pomodoro.png' : '/assets/timetable.png';
      else icon.textContent = Array.from(item.name)[0];
      shortcut.append(icon,create('span',item.name));
      if (known) {
        const summary = create('small',timer ? '专注计时' : '导入教务课表');
        summary.setAttribute('aria-hidden','true');
        shortcut.append(summary);
        if (screen === 'home') tileSummary(item,summary);
      }
      return shortcut;
    }));
    if (manager.hidden) return;
    $('installed-components').replaceChildren(...installed.map(item => {
      const row = create('div',undefined,'component-row');
      const info = create('div');
      info.append(create('strong',item.name),create('p',(item.builtin ? '内置' : '本机导入') + ' / ' + item.version,'quiet'));
      if (item.description) info.append(create('p',item.description,'quiet'));
      const actions = create('div',undefined,'component-row-actions');
      const toggle = item.enabled ? '停用' : '启用';
      if (item.enabled) actions.append(button('打开',() => open(item)));
      actions.append(button(toggle,() => update(item.id + '/enabled',{enabled:!item.enabled},item.name + '已' + toggle)));
      if (!item.builtin) actions.append(button('卸载',async () => {
        if (await ask('卸载 ' + item.name + '？','该组件在班讯内保存的数据会一并删除。','卸载')) {
          await update(item.id + '/remove',{},item.name + '已卸载');
        }
      }));
      row.append(info,actions);
      return row;
    }));
  }

  async function refresh() {
    installed = await api('components');
    render();
  }

  async function update(route, body, label) {
    try {
      await api('components/' + route,body);
      await refresh();
      message(label);
    } catch (error) {
      message(error.message,true);
    }
  }

  function ask(title, text, action) {
    $('component-confirm-title').textContent = title;
    $('component-confirm-text').textContent = text;
    $('component-confirm-ok').textContent = action;
    confirmation.returnValue = 'cancel';
    confirmation.showModal();
    return new Promise(resolve => {
      confirmation.addEventListener('close',() => resolve(confirmation.returnValue === 'confirm'),{once:true});
    });
  }

  async function manage() {
    navigate({screen:'manager'});
    try { await refresh(); }
    catch (error) { message(error.message,true); }
  }

  for (const area of ['competition','schedule']) {
    $('open-' + area).addEventListener('click',() => navigate({screen:'qq',area}));
  }
  $('home-review').addEventListener('click',event => {
    navigate({screen:'qq',area:event.currentTarget.dataset.area || 'competition'});
  });
  $('back-page').addEventListener('click',() => history.back());
  window.addEventListener('popstate', event => show(event.state || home));
  $('manage-components').addEventListener('click',manage);
  const importButtons = [$('add-component'),$('import-component')];
  for (const control of importButtons) control.addEventListener('click',() => chooser.click());
  chooser.addEventListener('change',async () => {
    const file = chooser.files[0];
    chooser.value = '';
    if (!file) return;
    if (!await ask('导入组件？','请确认你信任此文件的来源。','导入')) return;
    for (const control of importButtons) control.disabled = true;
    try {
      const response = await fetch('/api/components/import',{method:'POST',body:file});
      const data = await response.json();
      if (!response.ok) throw Error(data.detail || '暂时无法导入组件。');
      await refresh();
      message('组件已导入。');
    } catch (error) {
      message(error.message,true);
    } finally {
      for (const control of importButtons) control.disabled = false;
    }
  });

  window.addEventListener('message',async event => {
    if (!active || event.source !== frame.contentWindow || event.origin !== 'null') return;
    const request = event.data;
    if (!request || typeof request.id !== 'string' || request.id.length > 80 ||
        !['read','save'].includes(request.schoolqq)) return;
    const component = active;
    const route = 'components/' + component.id + '/state';
    let response;
    try {
      const value = request.schoolqq === 'read' ? await api(route) : await api(route,request.value);
      response = {value};
    } catch (error) {
      response = {error:error.message};
    }
    if (active === component && frame?.contentWindow === event.source) {
      event.source.postMessage({schoolqq:'result',id:request.id,...response},'*');
    }
  });

  if (history.state?.screen !== 'component') show(history.state?.screen ? history.state : home);
  refresh().then(() => {
    if (history.state?.screen === 'component' && !active) show(history.state);
  }).catch(error => message(error.message,true));
})();
