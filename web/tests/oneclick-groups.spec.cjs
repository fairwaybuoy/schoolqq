const {test, expect} = require('@playwright/test');
const path = require('node:path');

test('群名单延迟、重新读取和勾选', async ({page}) => {
  const root = path.resolve(__dirname, '../../windows/oneclick');
  const groups = [{id:'10001', name:'模拟课程群'}, {id:'10002', name:'模拟社团群'}];
  const status = {stage:'groups', group_list_state:'loading', groups:[], selected:[], coverage:[]};
  const writes = [];
  let refreshError = true;
  await page.route('http://group-picker.test/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/') return route.fulfill({path:path.join(root, 'index.html')});
    if (url.pathname === '/api/components') return route.fulfill({json:[]});
    if (url.pathname.startsWith('/assets/')) return route.fulfill({path:path.join(root,'assets',path.basename(url.pathname))});
    if (url.pathname === '/api/status') return route.fulfill({json:status});
    if (route.request().method() === 'POST') {
      writes.push([url.pathname, route.request().postDataJSON()]);
      if (url.pathname === '/api/groups/refresh' && refreshError) {
        return route.fulfill({status:503, json:{detail:'暂时无法刷新群列表。'}});
      }
      if (url.pathname === '/api/groups/refresh') status.group_list_state = 'loading';
      if (url.pathname === '/api/select') status.stage = 'scan';
      return route.fulfill({json:{ok:true}});
    }
    return route.abort();
  });

  await page.goto('http://group-picker.test/');
  const dialog = page.getByRole('dialog', {name:'选择要检索的群'});
  await expect(page.locator('#component-home')).toBeVisible();
  await expect(dialog).toBeHidden();
  await page.locator('#open-schedule').click();
  await dialog.getByRole('button',{name:'返回首页'}).click();
  await expect(page.locator('#component-home')).toBeVisible();
  await expect(dialog).toBeHidden();
  await page.locator('#open-competition').click();
  const search = dialog.getByRole('searchbox');
  const refresh = dialog.getByRole('button', {name:'重新读取'});
  const start = dialog.getByRole('button', {name:'开始检索'});
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('status')).toContainText('正在读取');
  await expect(start).toBeDisabled();
  await expect(refresh).toBeHidden();

  status.group_list_state = 'empty';
  await expect(refresh).toBeVisible();
  await refresh.click();
  await expect(dialog.getByRole('alert')).toHaveText('暂时无法刷新群列表。');
  refreshError = false;
  await refresh.click();
  await expect(dialog.getByRole('status')).toContainText('正在读取');
  await expect(dialog.getByRole('alert')).toBeHidden();
  status.group_list_state = 'error';
  await expect(refresh).toBeVisible();
  await expect(start).toBeDisabled();

  Object.assign(status, {group_list_state:'ready', groups:groups.slice()});
  const course = dialog.getByRole('checkbox', {name:/模拟课程群/});
  await course.check();
  await search.fill('课程');
  status.groups.push({id:'10003', name:'模拟课程讨论群'});
  await expect(dialog.getByRole('checkbox', {name:/模拟课程讨论群/})).toBeVisible();
  await expect(course).toBeChecked();
  await expect(search).toHaveValue('课程');
  await search.fill('找不到');
  await expect(dialog.getByRole('status')).toContainText('未找到符合');
  await expect(refresh).toBeHidden();
  await search.fill('');
  await expect(course).toBeChecked();
  await expect(dialog.getByRole('checkbox')).toHaveCount(3);
  expect(writes.map(([url]) => url)).toEqual(['/api/groups/refresh', '/api/groups/refresh']);
  await start.click();
  await expect(dialog).toBeHidden();
  expect(writes.at(-1)).toEqual(['/api/select', {group_ids:['10001']}]);
});
