'use strict';

(() => {
  const frame = $('component-frame');
  const chooser = $('component-file');
  const manager = $('component-manager');
  const confirmation = $('component-confirm');
  let installed = [];
  let screen = 'qq';
  let active = null;

  function button(name, action, style = 'secondary') {
    const element = create('button',name,style);
    element.type = 'button';
    element.addEventListener('click', action);
    return element;
  }

  function message(text, error = false) {
    $('component-message').textContent = text;
    $('component-message').className = error ? 'alert' : 'quiet';
    $('component-message').hidden = !text;
  }

  function show(next) {
    screen = next;
    $('qq-view').hidden = next !== 'qq';
    manager.hidden = next !== 'manager';
    $('component-view').hidden = next !== 'component';
    if (next !== 'component') {
      active = null;
      frame.removeAttribute('src');
    }
    if (next === 'manager') $('manager-title').focus();
    render();
  }

  function open(item) {
    active = item;
    $('component-title').textContent = item.name;
    frame.title = item.name;
    frame.src = '/components/' + item.id;
    show('component');
    $('component-title').focus();
  }

  function current(node, selected) {
    if (selected) node.setAttribute('aria-current','page');
    else node.removeAttribute('aria-current');
  }

  function render() {
    current($('open-qq'),screen === 'qq');
    current($('manage-components'),screen === 'manager');
    $('component-shortcuts').replaceChildren(...installed.filter(item => item.enabled).map(item => {
      const shortcut = button(item.name, () => open(item));
      current(shortcut,active?.id === item.id);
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
    show('manager');
    try { await refresh(); }
    catch (error) { message(error.message,true); }
  }

  $('open-qq').addEventListener('click',() => show('qq'));
  $('manage-components').addEventListener('click',manage);
  $('component-return').addEventListener('click',manage);
  $('import-component').addEventListener('click',() => chooser.click());
  chooser.addEventListener('change',async () => {
    const file = chooser.files[0];
    chooser.value = '';
    if (!file) return;
    if (!await ask('导入组件？','请确认你信任此文件的来源。','导入')) return;
    const control = $('import-component');
    control.disabled = true;
    try {
      const response = await fetch('/api/components/import',{method:'POST',body:file});
      const data = await response.json();
      if (!response.ok) throw Error(data.detail || '暂时无法导入组件。');
      await refresh();
      message('组件已导入。');
    } catch (error) {
      message(error.message,true);
    } finally {
      control.disabled = false;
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
    if (active === component && frame.contentWindow === event.source) {
      event.source.postMessage({schoolqq:'result',id:request.id,...response},'*');
    }
  });

  refresh().catch(() => {});
})();
