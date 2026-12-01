const {test, expect} = require('@playwright/test');
const path = require('node:path');

test('选群发送日期与通知日期独立，比赛和日程可恢复全部时间', async ({page}) => {
  const root = process.env.QQ_TEST_ASSETS || path.resolve(__dirname, '../../windows/oneclick');
  const group = {id:'10001',name:'模拟群'};
  const status = {stage:'groups', groups:[group], selected:[], group_list_state:'ready', coverage:[], result_revision:1};
  const notices = [
    ['competition','海报大赛',[{label:'报名截止',value:'2026-12-05'}, {label:'交作品截止',value:'2026-12-22'}]],
    ['competition','校园大赛',[{label:'比赛时间',value:'2026-12-05'}]],
    ['schedule','培训活动',[{label:'日程时间',value:'2026-12-04',end_value:'2026-12-06'}]],
    ['schedule','会议通知',[{label:'报名截止',value:'2026-12-05'},{label:'日程时间',value:'2026-12-09'}]],
    ['schedule','待定活动',[]],
  ].map(([section,title,dates],i) => ({section,title,dates,groups:[group.name],id:String(i),
    decision:'pending',sent:'2026-11-30T10:00:00+08:00',text:title}));
  const selections = [];
  await page.route('http://date-filter.test/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/') return route.fulfill({path:path.join(root,'index.html')});
    if (url.pathname === '/api/components') return route.fulfill({json:[]});
    if (url.pathname.startsWith('/assets/')) return route.fulfill({path:path.join(root,'assets',path.basename(url.pathname))});
    if (url.pathname === '/api/status') return route.fulfill({json:status});
    if (url.pathname === '/api/results') return route.fulfill({json:notices});
    if (url.pathname === '/api/select') {
      const body = route.request().postDataJSON();
      selections.push(body);
      Object.assign(status,{stage:'results',selected:[group],sent_from:body.sent_from,sent_to:body.sent_to});
    } else if (url.pathname === '/api/change-groups') status.stage = 'groups';
    else if (url.pathname === '/api/back-to-results') status.stage = 'results';
    else throw new Error('Unexpected request: '+url.pathname);
    return route.fulfill({json:{ok:true}});
  });
  await page.setViewportSize({width:390,height:840});
  await page.goto('http://date-filter.test/');
  await page.locator('#open-competition').click();
  const dialog = page.getByRole('dialog',{name:'选择要检索的群'});
  await expect(dialog).toBeVisible();
  await expect(page.locator('#sent-mode')).toHaveValue('all');
  await dialog.getByRole('checkbox').check();
  await page.locator('#sent-mode').selectOption('range');
  await page.locator('#sent-from').fill('2026-11-29');
  await page.locator('#sent-to').fill('2026-11-28');
  await expect(page.locator('#start-scan')).toBeDisabled();
  await page.locator('#sent-to').fill('2026-11-30');
  await page.locator('#start-scan').click();
  await expect(page.locator('.notice-title')).toHaveCount(2);
  expect(selections).toEqual([{group_ids:['10001'],sent_from:'2026-11-29',sent_to:'2026-11-30'}]);
  await expect(page.locator('#event-mode')).toHaveValue('all');
  await page.locator('#event-mode').selectOption('range');
  await page.locator('#event-from').fill('2026-12-05');
  await page.locator('#event-to').fill('2026-12-05');
  await expect(page.locator('.notice-title')).toHaveText(['海报大赛']);
  await expect(page.locator('.card .pill').first()).toContainText('报名截止');
  await page.locator('#event-from').fill('2026-12-06');
  await expect(page.locator('#event-error')).toBeVisible();
  await page.locator('#event-to').fill('');
  await expect(page.locator('.card .pill').first()).toContainText('交作品截止');
  await page.locator('#tab-schedule').click();
  await expect(page.locator('.notice-title')).toHaveCount(3);
  await page.locator('#event-mode').selectOption('range');
  await page.locator('#event-from').fill('2026-12-05');
  await page.locator('#event-to').fill('2026-12-05');
  await expect(page.locator('.notice-title')).toHaveText(['培训活动']);
  await page.locator('#event-mode').selectOption('all');
  await expect(page.locator('.notice-title')).toHaveCount(3);
  await page.locator('#tab-competition').click();
  await expect(page.locator('#event-from')).toHaveValue('2026-12-06');
  await page.locator('#event-mode').selectOption('all');
  await expect(page.locator('.notice-title')).toHaveCount(2);
  await page.locator('#change-groups').click();
  await expect(page.locator('#sent-to')).toHaveValue('2026-11-30');
  await page.locator('#sent-mode').selectOption('all');
  await page.locator('#leave-groups').click();
  await expect(dialog).toBeHidden();
  await page.locator('#change-groups').click();
  await expect(page.locator('#sent-from')).toHaveValue('2026-11-29');
  await page.locator('#sent-mode').selectOption('all');
  await page.locator('#start-scan').click();
  await expect(dialog).toBeHidden();
  expect(selections.at(-1)).toEqual({group_ids:['10001']});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
