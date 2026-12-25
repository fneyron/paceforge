// « Séance du jour » tapped on a phone (docs/notifications.md): the day's one session opens, or the day's panel when
// it holds several (a run and « Renforcement »).
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/notification.cjs
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961';
const out = process.env.PF_NOTIFICATION_SCREENSHOTS;

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 393, height: 852 }, isMobile: true, hasTouch: true, deviceScaleFactor: out ? 2 : 1 });
  const page = await context.newPage(), errors = []; page.setDefaultTimeout(8000);
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
  const days = await page.locator('.pf-cal-week-view a.pf-cal-day').evaluateAll(all => all.map(a => ({
    day: a.dataset.day, n: a.querySelectorAll('[data-open], [data-event]').length, planned: !a.querySelector('[data-href]') })));
  const tap = async day => { await page.goto('about:blank'); await page.goto(`${base}/coaching?d=${day}#seance-du-jour`, { waitUntil: 'networkidle' }); };
  const one = days.find(d => d.n === 1 && d.planned), two = days.find(d => d.n > 1 && d.planned);
  assert.ok(one && two, 'the preview holds a day of each: ' + JSON.stringify(days));

  await tap(one.day);
  assert.equal(await page.locator('.pf-cal-session.is-open').count(), 1, 'the session is open');
  assert.equal(await page.locator('#coach-addmenu[open]').count(), 0);
  assert.equal(new URL(page.url()).hash, '');
  if (out) await page.screenshot({ path: `${out}/une-seance.png` });
  await page.locator('.pf-cal-session.is-open [data-sclose]').first().click();
  await page.waitForFunction(() => !document.querySelector('.pf-cal-session.is-open'));

  await tap(two.day);
  assert.equal(await page.locator('.pf-cal-session.is-open').count(), 0);
  const listed = page.locator('#coach-addmenu[open] .pf-coach-menu-list [data-psession]:visible');
  assert.equal(await listed.count(), two.n, 'the panel names each session of the day');
  if (out) await page.screenshot({ path: `${out}/deux-seances.png` });
  await listed.first().click();
  await page.waitForSelector('.pf-cal-session.is-open .pf-cal-stitle');
  assert.equal(await page.locator('#coach-addmenu[open]').count(), 0, 'one panel at a time');

  assert.deepEqual(errors, []);
  await browser.close();
  console.log('Notification: the session, or the day\'s panel, opens.');
})().catch(e => { console.error(e); process.exit(1); });
