// The whole signed-in site in one document (static/js/tab-navigation.js, docs/navigation.md › « Sans rechargement »):
// no page of the walk loads a document again, a page seen comes back at once and as it was left, a change is read.
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/one-document.cjs [phone app computer changes late installed]
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961';

async function open(browser, options, native) {
  const context = await browser.newContext(options), page = await context.newPage();
  page.setDefaultTimeout(8000);
  const seen = { errors: [], documents: [], asked: [] };
  page.on('pageerror', e => seen.errors.push(e.stack));
  page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) seen.errors.push(m.text()); });
  page.on('request', r => { if (r.isNavigationRequest() && r.frame() === page.mainFrame()) seen.documents.push(r.method() + ' ' + new URL(r.url()).pathname); });
  if (native) await page.addInitScript(soft => {
    window.posted = []; window.ReactNativeWebView = { postMessage(m) { window.posted.push(JSON.parse(m)); } }; window.paceforgeNativeRefresh = 2;
    if (soft) window.paceforgeNativeSoft = 1;
  }, native === 'new');
  await page.goto(base + '/sante', { waitUntil: 'networkidle' });
  seen.documents.length = 0;
  page.path = () => { const u = new URL(page.url()); u.searchParams.delete('app_nav'); return u.pathname + u.search; };
  page.at = async want => {
    await page.waitForFunction(w => { const u = new URL(location.href); u.searchParams.delete('app_nav'); return new RegExp(w).test(u.pathname + u.search); }, want.source).catch(() => { throw new Error('expected ' + want + ', at ' + page.url()); });
    await page.waitForFunction(() => !document.querySelector('#main-content[aria-busy]'));
  };
  page.follow = async href => { await page.evaluate(h => { const a = document.createElement('a'); a.href = h; document.getElementById('main-content').appendChild(a); a.click(); a.remove(); }, href); };
  return { page, seen, context };
}
const back = page => page.locator('a.pf-back:visible').first().click();

async function walk(browser, name, options, native) {
  const { page, seen, context } = await open(browser, options, native);
  const nav = options.viewport.width < 900 ? '.pf-tabbar' : '.pf-nav';
  // in the app the bar is the app's: it asks the page (mobile/App.tsx)
  const tab = async (href, want) => {
    if (native) await page.evaluate(h => { paceforgeTabs.navigate(h, 'tab'); }, href); else await page.click(`${nav} a[href="${href}"]`);
    await page.at(want);
  };

  // the three tabs, then each again: at once, no request before it shows
  await tab('/coaching', /^\/coaching/);
  await page.waitForFunction(() => document.querySelector('.pf-coach')?.dataset.calendar === '1');
  assert.equal(await page.locator(`${nav} [aria-current]`).innerText(), 'Coaching');
  await tab('/simulator', /^\/simulator$/);
  await page.evaluate(() => { document.getElementById('main-content').dataset.mark = 'courses'; });
  await tab('/sante', /^\/sante$/);
  await page.route('**/simulator', async r => { await new Promise(d => setTimeout(d, 700)); await r.continue(); });
  const t0 = Date.now(); await tab('/simulator', /^\/simulator$/);
  assert.ok(Date.now() - t0 < 500, 'a page already seen waited for the server');
  assert.equal(await page.locator('#main-content').getAttribute('data-mark'), 'courses');
  await page.unroute('**/simulator');

  // Coaching: a week further, a day, an activity, back: the same week, the same scroll, its calendar alive
  await tab('/coaching', /^\/coaching/);
  const run = page.locator('.pf-cal-week-view a.pf-cal-day [data-href]:visible').first();
  const from = page.path();
  if (await run.count()) await run.click();   // the week's grid of a computer opens the day first
  else await page.follow(await page.evaluate(() => document.querySelector('.pf-coach [data-href^="/activity/"], .pf-coach a[href^="/activity/"]')?.getAttribute('href') || document.querySelector('.pf-coach [data-href^="/activity/"]').dataset.href)); await page.at(/^\/activity\/\d+/);
  assert.equal((await page.locator('a.pf-back:visible').first().innerText()).trim(), 'Coaching');
  await back(page); await page.at(/^\/coaching/);
  assert.equal(page.path(), from);
  const day = page.locator('a.pf-cal-day:visible').last(), iso = await day.getAttribute('data-day');
  let gets = 0; page.on('request', r => { if (/\/coaching/.test(r.url()) && r.headers()['hx-request']) gets++; });
  await day.locator('.pf-cal-date').click();
  await page.waitForFunction(d => new URLSearchParams(location.search).get('jour') === d, iso);
  assert.equal(gets, 1, 'the calendar answered twice: its listeners were added again');
  await page.keyboard.press('Escape'); await page.waitForTimeout(100);

  // through « + »: the events, the form, the event made; the form is no place to go back to
  await page.waitForTimeout(400);
  if (!(await page.locator('#coach-add-event').isVisible())) await page.click('#coach-addmenu summary');
  await page.click('#coach-add-event'); await page.at(/evenements\/nouveau/);
  await page.fill('[name=title]', 'Sortie fluide');
  await page.fill('[name=starts_on]', new Date(Date.now() + 9 * 864e5).toISOString().slice(0, 10));
  await page.click('#ev-save'); await page.at(/evenements\/\d+(\?|$)/);
  assert.equal((await page.locator('h1').first().innerText()).trim(), 'Sortie fluide');
  await page.click('#ev-answer-peutetre'); await page.at(/evenements\/\d+(\?|$)/);
  await page.waitForFunction(() => document.querySelector('#ev-answer-peutetre')?.getAttribute('aria-pressed') === 'true' || document.querySelector('#ev-answer-peutetre.is-on, #ev-answer-peutetre[aria-current]'));
  await back(page); await page.at(/^\/coaching/);
  await page.goBack().catch(() => {}); await page.waitForTimeout(400);
  assert.equal(await page.locator('#ev-form').count(), 0, 'back opened the form already sent');

  // « Modifier mon plan »: a switch saved in place, at the same scroll
  await page.follow('/coaching?refaire=1'); await page.at(/refaire=1/);
  await page.waitForTimeout(200);
  await page.follow('/settings'); await page.at(/^\/settings/);
  await page.evaluate(() => document.getElementById('notifications').scrollIntoView({ block: 'start', behavior: 'instant' }));
  const y = await page.evaluate(() => scrollY), select = page.locator('#notif-matin');
  const value = await select.evaluate(el => [...el.options].find(o => !o.selected).value);
  await select.selectOption(value);
  await page.waitForFunction(() => !document.querySelector('.pf-page-bar') && !document.querySelector('[data-pf-sending]'));
  await page.waitForTimeout(400);
  assert.equal(await page.locator('#notif-matin').inputValue(), value);
  assert.ok(Math.abs(await page.evaluate(() => scrollY) - y) < 4, 'a setting saved moved the page');

  // the tests, a race's plan, and back
  for (const p of ['/coaching/tests', '/sante/lactate', '/sante/muscles', '/coaching/evenements', '/coaching/athletes', '/activities', '/sante/aide', '/sante/sources']) {
    await page.follow(p); await page.at(new RegExp('^' + p)); await page.waitForTimeout(120);
  }
  await page.evaluate(() => { const b = document.querySelector('main'); });
  await page.follow('/simulator'); await page.at(/^\/simulator$/);
  await page.locator('a[href^="/simulator/routes/"]').first().click(); await page.at(/^\/simulator\/routes\/\d+/);
  await page.waitForFunction(() => document.getElementById('simulator-root')?.pfPlanReady && document.querySelector('#elevChart svg'));
  await back(page); await page.at(/^\/simulator$/);
  assert.equal(await page.evaluate(() => typeof window.paceforgeBeforeLeave), 'undefined', 'the plan left still saves');
  await page.locator('a[href^="/simulator/routes/"]').first().click(); await page.at(/^\/simulator\/routes\/\d+/);
  await page.waitForFunction(() => document.getElementById('simulator-root')?.pfPlanReady && document.querySelector('#elevChart svg'));
  await tab('/sante', /^\/sante$/);
  await page.waitForFunction(() => { const all = [...document.querySelectorAll('[data-ec]')].filter(e => e.clientWidth); return all.length && all.every(e => e.querySelector('svg, canvas')); });
  await page.waitForTimeout(300);
  assert.deepEqual(seen.documents, [], 'a whole document was loaded');
  assert.equal(await page.locator('#main-content').count(), 1);
  assert.equal(await page.locator('#page-scripts').count(), 1);
  assert.deepEqual(seen.errors, []);
  await context.close();
  console.log('ok', name);
}

// a change makes the pages kept out of date; an app installed before keeps its whole documents
async function fresh(browser) {
  const { page, seen, context } = await open(browser, { viewport: { width: 1280, height: 900 } });
  await page.click('.pf-nav a[href="/simulator"]'); await page.at(/^\/simulator$/);
  await page.evaluate(() => { document.getElementById('main-content').dataset.mark = 'old'; });
  await page.click('.pf-nav a[href="/coaching"]'); await page.at(/^\/coaching/);
  const id = await page.evaluate(async () => { const a = await (await fetch('/simulator')).text(); return a.match(/simulator\/routes\/(\d+)/)[1]; });
  await page.evaluate(i => fetch('/api/simulator/routes/' + i, { method: 'PATCH', body: new URLSearchParams({ name: 'Nom changé' }) }), id);
  await page.click('.pf-nav a[href="/simulator"]'); await page.at(/^\/simulator$/);
  await page.getByText('Nom changé').first().waitFor();
  assert.equal(await page.locator('#main-content').getAttribute('data-mark'), null);
  // the quiet read of a page unchanged leaves it alone
  await page.evaluate(() => { document.getElementById('main-content').dataset.mark = 'same'; });
  await page.click('.pf-nav a[href="/coaching"]'); await page.at(/^\/coaching/);
  await page.evaluate(() => { const now = Date.now; Date.now = () => now() + 60000; });
  await page.click('.pf-nav a[href="/simulator"]'); await page.at(/^\/simulator$/);
  await page.waitForLoadState('networkidle'); await page.waitForTimeout(300);
  assert.equal(await page.locator('#main-content').getAttribute('data-mark'), 'same', 'the same answer drew the page again');
  assert.deepEqual(seen.documents, []); assert.deepEqual(seen.errors, []);
  await context.close(); console.log('ok changes');
}
// a race's plan left while its weather is on the way: the late answer neither draws nor saves over the page after it
async function late(browser) {
  const { page, seen, context } = await open(browser, { viewport: { width: 1280, height: 900 } });
  let answer, saves = 0;
  const held = new Promise(done => { answer = done; });
  await page.route('**/api/simulator/weather', async r => { await held; await r.fulfill({ json: { error: 'essai' } }).catch(() => {}); });
  page.on('request', r => { if (r.method() === 'POST' && /\/api\/simulator\/routes$/.test(r.url())) saves++; });
  await page.follow('/simulator'); await page.at(/^\/simulator$/);
  const asked = page.waitForRequest('**/api/simulator/weather', { timeout: 3000 }).catch(() => null);
  await page.locator('a[href^="/simulator/routes/"]').first().click(); await page.at(/^\/simulator\/routes\/\d+/);
  assert.ok(await asked, 'this preview asks for no weather: the check is empty');
  await page.follow('/sante'); await page.at(/^\/sante$/);
  saves = 0; answer(); await page.waitForTimeout(1300);
  assert.equal(saves, 0, 'a plan left was saved'); assert.deepEqual(seen.errors, []);
  await context.close(); console.log('ok late weather');
}
async function installed(browser) {
  const { page, seen, context } = await open(browser, { viewport: { width: 393, height: 760 }, isMobile: true, hasTouch: true }, 'old');
  await page.follow('/coaching'); await page.at(/^\/coaching/); await page.waitForLoadState('networkidle');
  assert.deepEqual(seen.documents, ['GET /coaching']);
  assert.equal(await page.evaluate(() => paceforgeTabs.navigate('/simulator')), false);
  assert.deepEqual(seen.errors, []);
  await context.close(); console.log('ok app already installed');
}
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const phone = { viewport: { width: 393, height: 760 }, isMobile: true, hasTouch: true };
    const parts = {
      phone: () => walk(browser, 'phone', phone),
      app: () => walk(browser, 'app', phone, 'new'),
      computer: () => walk(browser, 'computer', { viewport: { width: 1280, height: 900 } }),
      changes: () => fresh(browser),
      late: () => late(browser),
      installed: () => installed(browser),
    };
    for (const part of process.argv.length > 2 ? process.argv.slice(2) : Object.keys(parts)) await parts[part]();
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
