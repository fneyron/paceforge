// « Séance du jour » tapped on a phone (docs/notifications.md): the day's one session opens; a day that holds several
// (a run and « Renforcement ») comes in sight in the week, without a panel that lists them again.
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

  // several: the week shows them, each one tap away, and no panel lists them a second time
  await tap(two.day);
  assert.equal(await page.locator('.pf-cal-session.is-open').count(), 0);
  assert.equal(await page.locator('#coach-addmenu[open]').count(), 0, 'no panel over the week');
  const row = page.locator(`.pf-cal-week-view a.pf-cal-day.is-selected[data-day="${two.day}"]`);
  assert.equal(await row.count(), 1);
  const box = await row.boundingBox();
  assert.ok(box.y >= 0 && box.y + box.height <= 852, 'the day is in sight: ' + JSON.stringify(box));
  if (out) await page.screenshot({ path: `${out}/deux-seances.png` });
  // a day tapped in the week is chosen, without a panel: « + » alone holds what can be done with it, and names it
  const next = days[days.findIndex(d => d.day === two.day) + 1] || days[0];
  await page.locator(`.pf-cal-week-view a.pf-cal-day[data-day="${next.day}"] .pf-cal-date`).click();
  await page.waitForSelector(`.pf-cal-week-view a.pf-cal-day.is-selected[data-day="${next.day}"]`);
  await page.waitForTimeout(300);
  assert.equal(await page.locator('#coach-addmenu[open]').count(), 0, 'no panel for a day tapped in the week');
  await page.click('#coach-addmenu summary');
  assert.ok(await page.locator('#coach-addmenu[open] #coach-add-session').isVisible(), '« + » holds the actions');
  assert.equal(await page.locator('#coach-addmenu[open] .pf-coach-menu-list').isVisible(), false, 'and does not list the day');
  await page.locator('#coach-addmenu [data-pclose]').click();
  // the month's cells name nothing: there the panel lists the day, and only lists it
  await page.click('#coach-vue-mois');
  await tap(two.day);
  const listed = page.locator('#coach-addmenu[open] .pf-coach-menu-list [data-psession]:visible');
  assert.equal(await listed.count(), two.n, 'from the month, the panel names each session of the day');
  assert.equal(await page.locator('#coach-addmenu[open] #coach-add-session').isVisible(), false, 'the actions are in « + » only');
  await listed.first().click();
  await page.waitForSelector('.pf-cal-session.is-open .pf-cal-stitle');
  assert.equal(await page.locator('#coach-addmenu[open]').count(), 0, 'one panel at a time');

  // from Santé (owner, 26 Dec 2026: « Je clique sur séance du jour depuis santé et je reviens jatterie sur coaching »):
  // the session's « Retour », like the browser's back, leads to Santé, never to the calendar under it
  const fromSante = async () => {
    await page.goto(base + '/sante', { waitUntil: 'networkidle' });
    await page.locator('a[href*="#seance-"]').first().click();
    await page.waitForSelector('.pf-cal-session.is-open .pf-cal-stitle');
  };
  await fromSante();
  await page.locator('.pf-cal-session.is-open [data-sclose]').first().click();
  await page.waitForFunction(() => location.pathname === '/sante');
  assert.equal(await page.locator('.pf-cal-session.is-open').count(), 0);
  await fromSante();
  await page.goBack();
  await page.waitForFunction(() => location.pathname === '/sante');
  // and Coaching opened afterwards is the calendar, with no session left open over it
  await page.locator('.pf-tabbar a[href="/coaching"]:visible').first().click();
  await page.waitForFunction(() => location.pathname === '/coaching');
  await page.waitForTimeout(300);
  assert.equal(await page.locator('.pf-cal-session.is-open').count(), 0, 'Coaching comes back as the calendar');

  assert.deepEqual(errors, []);
  await browser.close();
  console.log('Notification: the session opens, or its day comes in sight.');
})().catch(e => { console.error(e); process.exit(1); });
