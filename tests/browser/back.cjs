// « ‹ Retour » leads where the person came from (static/js/back.js, docs/navigation.md).
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/back.cjs
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { coachingTab } = require('./app-shell.cjs');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961';
const out = process.env.PF_BACK_SCREENSHOTS;
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148';

async function scenario(browser, name, { app, noHistoryApi }) {
  const context = await browser.newContext({ viewport: { width: 393, height: 760 }, isMobile: true, hasTouch: true, ...(app ? { userAgent: IPHONE } : {}), ...(out ? { deviceScaleFactor: 2 } : {}) });
  const page = await context.newPage(), errors = []; page.setDefaultTimeout(8000);
  page.on('pageerror', e => errors.push(e.message));
  if (app) {
    await page.addInitScript(() => {
      window.posted = []; window.ReactNativeWebView = { postMessage(m) { window.posted.push(JSON.parse(m)); } }; window.paceforgeNativeRefresh = 2;
      const mark = () => document.documentElement.classList.add('pf-native', 'pf-native-settings', 'pf-native-compact');
      if (document.documentElement) mark();
      else new MutationObserver((_, o) => { if (document.documentElement) { o.disconnect(); mark(); } }).observe(document, { childList: true });
    });
    await page.addInitScript(coachingTab);
  }
  if (noHistoryApi) await page.addInitScript(() => Object.defineProperty(window, 'navigation', { value: undefined }));
  const at = () => { const u = new URL(page.url()); u.searchParams.delete('app_nav'); return u.pathname + u.search; };
  const link = () => page.locator('a.pf-back:visible').first();
  const settle = async want => {
    await page.waitForFunction(w => { const u = new URL(location.href); u.searchParams.delete('app_nav'); return typeof w === 'string' ? u.pathname + u.search === w : new RegExp(w.re).test(u.pathname + u.search); },
      typeof want === 'string' ? want : { re: want.source }, { timeout: 8000 }).catch(e => { throw new Error('expected ' + want + ', at ' + page.url()); });
    await page.waitForLoadState('networkidle');
  };
  const back = async want => { await link().click(); await settle(want); };
  const shot = async file => { if (out) await page.screenshot({ path: `${out}/${name}-${file}.png` }); };
  const slide = async dx => {
    const cdp = await context.newCDPSession(page), y = 420;
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: 8, y }] });
    for (let i = 1; i <= 8; i++) { await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: 8 + dx * i / 8, y }] }); await page.waitForTimeout(25); }
    await shot('slide');
    await page.waitForTimeout(dx < 100 ? 300 : 0);   // held: a short slow slide is not a flick
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  };

  // the owner's case: Coaching › a day › « Événement » › back is Coaching, at that day, never the events' list
  await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
  const day = page.locator('.pf-cal-week-view a.pf-cal-day:visible').last(), iso = await day.getAttribute('data-day');
  await day.locator('.pf-cal-date').click();
  await page.waitForFunction(d => new URLSearchParams(location.search).get('jour') === d, iso);
  const open = page.locator('.pf-cal-session.is-open [data-sclose]');
  if (await open.count()) { await open.click(); await page.waitForTimeout(200); }
  const coaching = at();
  await page.locator('#coach-day-event').click();
  await settle(/evenements\/nouveau/);
  assert.equal((await link().innerText()).trim(), 'Coaching');
  await shot('nouvel-evenement');
  await back(coaching);
  assert.equal(await page.locator('.pf-cal-week-view .is-selected').getAttribute('data-day'), iso, 'the day chosen is still open');

  // « Annuler » is the same way
  await page.locator('#coach-day-event').click(); await settle(/evenements\/nouveau/);
  await page.getByRole('link', { name: 'Annuler' }).click(); await settle(coaching);

  // the form sent is no place to go back to: the event made leads to Coaching; edited, still
  await page.locator('#coach-day-event').click(); await settle(/evenements\/nouveau/);
  await page.fill('[name=title]', 'Sortie du lac');
  await page.fill('[name=starts_on]', new Date(Date.now() + 9 * 864e5).toISOString().slice(0, 10));   // the preview's « today » is a past Thursday
  await page.click('#ev-save');
  await settle(/evenements\/\d+/);
  const event = at().split('?')[0];
  assert.equal((await link().innerText()).trim(), 'Coaching');
  await page.click('#ev-answer-peutetre'); await settle(event);
  await page.click('#ev-edit'); await settle(event + '/modifier');
  assert.equal((await link().innerText()).trim(), 'Sortie du lac');
  await page.click('#ev-save'); await settle(event);
  assert.equal((await link().innerText()).trim(), 'Coaching');
  await back(coaching);

  // through the list: back to the list, then to Coaching
  await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
  await page.click('#coach-addmenu summary'); await page.click('#coach-events-list'); await settle('/coaching/evenements');
  await page.locator('.pf-ev-row[href="' + event + '"]').click(); await settle(event);
  assert.equal((await link().innerText()).trim(), 'Événements');
  await back('/coaching/evenements');
  assert.equal((await link().innerText()).trim(), 'Coaching');
  // the app opens the tab again where it was left (app_nav): the way back holds
  await page.goto(base + '/sante', { waitUntil: 'networkidle' });
  await page.goto(base + '/coaching/evenements?app_nav=1-1', { waitUntil: 'networkidle' });
  assert.equal((await link().innerText()).trim(), 'Coaching');
  await back('/coaching');

  // opened from nowhere (a shared address): the page above
  const fresh = await context.newPage();
  await fresh.goto(base + event, { waitUntil: 'networkidle' });
  assert.equal((await fresh.locator('a.pf-back:visible').first().innerText()).trim(), 'Événements');
  await fresh.close();

  // an activity opened from Activités scrolled down: back at the same place
  await page.goto(base + '/activities', { waitUntil: 'networkidle' });
  const row = page.locator('[id^="activity-row-"]').nth(8);
  await row.scrollIntoViewIfNeeded(); await page.waitForTimeout(100);
  const y = await page.evaluate(() => scrollY);
  await row.locator('a').first().or(row).first().click(); await settle(/^\/activity\/\d+/);
  const activity = at();
  assert.equal((await link().innerText()).trim(), 'Activités');
  // Réglages from there: the way back names the activity (cut to one line), then the list again
  const title = (await page.locator('h1').first().innerText()).trim();
  await page.evaluate(() => { const a = document.createElement('a'); a.href = '/settings#max-heart-rate'; a.id = 'to-settings'; a.textContent = 'x'; document.querySelector('main').prepend(a); });
  await page.click('#to-settings'); await settle('/settings');
  assert.equal((await link().innerText()).trim(), title);
  await shot('reglages');
  await back(activity);
  await back('/activities');
  await page.waitForFunction(v => Math.abs(scrollY - v) < 40, y, { timeout: 5000 });

  // Réglages opened by its address has no way back to invent; a public page's leads to Réglages
  await page.evaluate(() => sessionStorage.clear());
  await page.goto(base + '/settings', { waitUntil: 'networkidle' });
  assert.equal(await page.locator('a.pf-back:visible').count(), 0);
  await page.locator('a[href="/privacy"]').last().click(); await settle('/privacy');
  assert.equal((await link().innerText()).trim(), 'Réglages');
  await back('/settings');

  if (app) {
    assert.equal(await page.evaluate(() => window.posted.some(m => m.type === 'page-back' && m.link === false)), true);
    // the slide from the left edge: a short one stays, a long one goes back
    await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
    await page.click('#coach-addmenu summary'); await page.click('#coach-events-list'); await settle('/coaching/evenements');
    await slide(60); await page.waitForTimeout(400);
    assert.equal(at(), '/coaching/evenements');
    assert.equal(await page.evaluate(() => document.getElementById('main-content').style.transform), '');
    await slide(240); await settle('/coaching');
    // at a tab's own page there is nothing to slide
    await slide(240); await page.waitForTimeout(300); assert.equal(at(), '/coaching');
    // a session open over the page: the slide closes it
    await page.locator('.pf-cal-week-view .pf-cal-item:visible').first().click();
    await page.locator('.pf-cal-session.is-open [data-sclose]').waitFor();
    const opened = at();
    await slide(240); await page.waitForFunction(() => !document.querySelector('.pf-cal-session.is-open'));
    assert.equal(at().split('?')[0], '/coaching', opened);
    // Android's back key and the active tab touched again
    await page.click('#coach-addmenu summary'); await page.click('#coach-events-list'); await settle('/coaching/evenements');
    assert.equal(await page.evaluate(() => window.paceforgeBack()), true); await settle(/^\/coaching(\?|$)/);
    assert.equal(await page.evaluate(() => window.paceforgeBack()), false);
    await page.click('#coach-addmenu summary'); await page.click('#coach-events-list'); await settle('/coaching/evenements');
    await page.evaluate(() => { window.paceforgeTabAgain('/coaching'); }); await settle('/coaching');
    await page.evaluate(() => scrollTo({ top: 500, behavior: 'instant' }));
    await page.evaluate(() => window.paceforgeTabAgain('/coaching'));
    await page.waitForFunction(() => scrollY === 0);
  }

  // a run opened inside a session: back, that session is open again
  await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
  const done = page.locator('.pf-cal-week-view a.pf-cal-day:has(.is-done):visible').first();
  if (await done.count()) {
    await done.locator('.is-done').first().click();
    await page.locator('.pf-cal-session.is-open [data-sclose]').waitFor();
    const run = page.locator('.pf-cal-session.is-open a[href^="/activity/"]').first(), sid = await page.locator('.pf-cal-session.is-open').getAttribute('data-sid');
    await run.click(); await settle(/^\/activity\/\d+/);
    assert.equal((await link().innerText()).trim(), 'Coaching');
    await link().click(); await settle(/^\/coaching/);
    if (!noHistoryApi) assert.equal(await page.locator('.pf-cal-session.is-open').getAttribute('data-sid'), sid);
  } else throw new Error('no run in the week shown');
  assert.deepEqual(errors, []);
  await context.close();
  console.log('ok', name);
}
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    await Promise.all([['app', { app: true }], ['app-ancien', { app: true, noHistoryApi: true }], ['navigateur', {}]].map(([n, o]) => scenario(browser, n, o)));
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
