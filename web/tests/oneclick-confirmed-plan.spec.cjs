const {test, expect} = require('@playwright/test');
const path = require('node:path');

test('右侧按时间汇总已确认的比赛和日程', async ({page}) => {
  const assets = process.env.QQ_TEST_ASSETS || path.resolve(__dirname, '../../windows/oneclick');
  const status = {stage:'results', coverage:[{name:'演示群',total:21,state:'available'}], result_revision:1};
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
    if (uri.startsWith('/assets/')) return route.fulfill({path:path.join(assets,'assets',path.basename(uri))});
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
  await page.setViewportSize({width:1280,height:810});
  await page.goto('http://confirmed.test');
  await expect(page.locator('#home-events .home-event')).toHaveCount(1);
  await expect(page.locator('#home-events')).toContainText('班会');
  await page.locator('#home-week [data-day="2026-12-03"]').click();
  await expect(page.locator('#home-events')).toContainText('海报大赛');
  await page.locator('#open-schedule').click();
  await expect(page.locator('#tab-schedule')).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'返回上一页'}).click();
  await expect(page.locator('#component-home')).toBeVisible();
  await page.locator('#open-competition').click();
  await expect(page.locator('#selection-status')).toHaveText('已确认 5 条，还有 2 条未确认');
  if (process.env.QQ_TIMELINE_PREVIEW) {
    await page.locator('#results').screenshot({path:process.env.QQ_TIMELINE_PREVIEW});
  }
  await page.locator('#search').fill('没有这个标题');
  const plan = page.locator('#plan-view');
  const titles = plan.locator('#plan-list .notice-title');
  const review = page.locator('#review-view');
  expect((await plan.boundingBox()).x).toBeGreaterThan((await review.boundingBox()).x);
  await expect(titles).toHaveText(['班会','海报大赛','春季实习','上周活动','时间待定的大赛']);
  await expect(plan.locator('#plan-list li').filter({hasText:'上周活动'}).getByText('已过期')).toBeVisible();
  await expect(plan.locator('#plan-list .expired')).toHaveCount(1);
  expect(writes).toEqual([]);
  await titles.first().click();
  await expect(page.getByRole('dialog',{name:'班会'})).toBeVisible();
  await page.locator('#close-detail').click();
  await page.reload();
  await expect(titles).toHaveCount(5);
  const unconfirmed = review.locator('#review-cards .card');
  await unconfirmed.filter({hasText:'待决定的比赛'}).getByRole('button',{name:'放弃',exact:true}).click();
  await expect(page.locator('#selection-status')).toHaveText('已确认 5 条，还有 1 条未确认');
  await page.getByRole('button',{name:'撤销'}).click();
  await expect(unconfirmed.filter({hasText:'待决定的比赛'})).toBeVisible();
  await page.locator('#tab-schedule').click();
  await unconfirmed.filter({hasText:'待补时间的培训'}).getByRole('button',{name:'确认',exact:true}).click();
  await expect(titles).toHaveCount(6);
  await expect(titles.last()).toHaveText('待补时间的培训');
  expect(writes).toEqual(['5','5','6']);
  await page.setViewportSize({width:375,height:810});
  await page.getByRole('button',{name:'查看时间线'}).click();
  await expect(plan.getByRole('heading')).toBeFocused();
  await plan.getByRole('button',{name:'返回通知'}).click();
  await expect(page.locator('#results-title')).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  rows.forEach(row => {row.decision = 'pending';});
  status.result_revision++;
  await expect(page.locator('#selection-status')).toHaveText('已确认 0 条，还有 8 条未确认');
  await expect(plan.locator('#plan-empty')).toBeVisible();
  expect(writes).toHaveLength(3);

  // 使用与上海不同的浏览器系统时区也应得到同一结果。
  rows[0].dates = [{label:'日程时间',value:'2026-12-01T07:00+08:00',end_value:'2026-12-01T08:05+08:00'}];
  rows[1].dates = [{label:'报名截止',value:'2026-11-30'}, {label:'比赛时间',value:'2026-12-01'}];
  rows[2].dates = [{label:'日程时间',value:'2026-12-01T10:00+08:00'}];
  for (const row of rows.slice(0,5)) row.decision = 'confirmed';
  rows[5].dates = [{label:'报名截止',value:'2026-12-01T07:30+08:00'}];
  status.result_revision++;
  await expect(titles).toHaveCount(5);
  await page.locator('#tab-competition').click();
  await expect(unconfirmed.filter({hasText:'待决定的比赛'}).getByText('已过期')).toBeVisible();
  await expect(titles).not.toContainText(['待决定的比赛']);
  const rowFor = title => plan.locator('#plan-list li').filter({has:page.getByRole('button',{name:title,exact:true})});
  await expect(rowFor('班会').locator('.expired')).toHaveCount(0);
  await rowFor('班会').getByRole('button').click();
  await expect(page.locator('#detail-expired')).toBeHidden();
  await page.clock.setFixedTime(new Date('2026-12-01T08:05:00+08:00'));
  await expect(page.locator('#detail-expired')).toBeVisible();
  await page.locator('#close-detail').click();
  await expect(rowFor('班会').getByText('已过期')).toBeVisible();
  await expect(titles).toHaveText(['海报大赛','春季实习','班会','上周活动','时间待定的大赛']);
  await expect(rowFor('海报大赛').locator('.expired')).toHaveCount(0);
  await page.clock.setFixedTime(new Date('2026-12-02T00:00:00+08:00'));
  await expect(rowFor('海报大赛').getByText('已过期')).toBeVisible();
  await expect(rowFor('时间待定的大赛').locator('.expired')).toHaveCount(0);
  await expect(page.locator('#confirmed-cards .card').filter({hasText:'海报大赛'}).getByText('已过期')).toBeVisible();
  await page.locator('#tab-schedule').click();
  await expect(page.locator('#confirmed-cards .card').filter({hasText:'班会'}).getByText('已过期')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
