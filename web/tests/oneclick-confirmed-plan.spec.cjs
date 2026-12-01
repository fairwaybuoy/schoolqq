const {test, expect} = require('@playwright/test');
const path = require('node:path');

test('总确认跨区汇总，只提醒未确认的通知', async ({page}) => {
  const assets = process.env.QQ_TEST_ASSETS || path.resolve(__dirname, '../../windows/oneclick');
  const status = {stage:'results', coverage:[], result_revision:1};
  const writes = [];
  const rows = [
    ['schedule','班会','confirmed','2026-11-30','2026-12-02'],
    ['competition','海报大赛','confirmed','2026-12-03'],
    ['schedule','春季实习','confirmed','2027-03-01'],
    ['schedule','上周活动','confirmed','2026-11-29'],
    ['competition','时间待定的大赛','confirmed',null],
    ['competition','待决定的比赛','pending',null],
    ['schedule','待补时间的培训','incomplete',null],
    ['competition','已放弃的比赛','dismissed',null],
  ].map(([section,title,decision,start,end],i) => ({
    id:String(i), section,title,decision,text:title,groups:['演示群'],sent:'2026-11-20T10:00:00+08:00',
    dates:start ? [{label:section === 'schedule' ? '日程时间':'报名截止', value:start,end_value:end}] : [],
  }));
  await page.clock.setFixedTime(new Date('2026-12-01T08:00:00+08:00'));
  await page.route('http://confirmed.test/**', async route => {
    const uri = new URL(route.request().url()).pathname;
    if (uri === '/') return route.fulfill({path:path.join(assets,'index.html')});
    if (uri.startsWith('/assets/')) return route.fulfill({path:path.join(assets,path.basename(uri))});
    if (uri === '/api/status') return route.fulfill({json:status});
    if (uri === '/api/components') return route.fulfill({json:[]});
    if (uri === '/api/results') return route.fulfill({json:rows});
    if (/^\/api\/results\/\d+\/decision$/.test(uri)) {
      const row = rows.find(r => r.id === uri.split('/')[3]);
      const choice = route.request().postDataJSON();
      expect(choice.expected).toBe(row.decision);
      row.decision = choice.value;
      writes.push(row.id);
      status.result_revision++;
      return route.fulfill({json:{decision:row.decision}});
    }
    throw Error(uri);
  });
  await page.setViewportSize({width:375,height:810});
  await page.goto('http://confirmed.test');
  await expect(page.locator('#selection-status')).toContainText('已选 5 条，还有 2 条未确认');
  await page.locator('#search').fill('没有这个标题');
  await page.locator('#finish-review').click();
  const plan = page.locator('#plan-view');
  const titles = plan.locator('#plan-list .notice-title');
  await expect(titles).toHaveText(['班会','海报大赛','春季实习','上周活动','时间待定的大赛']);
  await expect(plan.locator('#pending-count')).toHaveText('还有 2 条未确认，其中 1 条信息不全');
  expect(writes).toEqual([]);
  await titles.first().click();
  await expect(page.getByRole('dialog',{name:'班会'})).toBeVisible();
  await page.locator('#close-detail').click();
  await page.reload();
  await expect(titles).toHaveCount(5);
  await plan.locator('#pending-reminder summary').click();
  const unconfirmed = plan.locator('#pending-cards .card');
  await expect(unconfirmed).toHaveCount(2);
  await unconfirmed.filter({hasText:'待决定的比赛'}).getByRole('button',{name:'放弃',exact:true}).click();
  await expect(plan.locator('#pending-count')).toHaveText('还有 1 条未确认，其中 1 条信息不全');
  await unconfirmed.filter({hasText:'待补时间的培训'}).getByRole('button',{name:'确认',exact:true}).click();
  await expect(titles).toHaveCount(6);
  await expect(plan.locator('#pending-reminder')).toBeHidden();
  expect(writes).toEqual(['5','6']);
  await expect(page.getByText('课程表功能待开发。')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await plan.getByRole('button',{name:'返回通知'}).click();
  rows.forEach(row => {row.decision = 'pending';});
  status.result_revision++;
  await expect(page.locator('#selection-status')).toHaveText('已选 0 条，还有 8 条未确认');
  await page.locator('#finish-review').click();
  await expect(plan.locator('#plan-empty')).toBeVisible();
  await expect(plan.locator('#pending-count')).toHaveText('还有 8 条未确认');
  expect(writes).toHaveLength(2);
});
