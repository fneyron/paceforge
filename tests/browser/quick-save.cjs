// A setting answers the finger, not the server (static/js/quick-save.js, docs/navigation.md › « Un réglage répond au
// doigt »): shown at once on a slow network, every tap kept, the page not drawn again, a refusal said and undone.
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/quick-save.cjs   (PF_BROWSER=webkit: the iPhone's engine)
const playwright = require('playwright'), { devices } = playwright;
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961';
const PLAN = '/coaching?refaire=1&outil=agenda', SLOW = 1200;
const sleep = ms => new Promise(done => setTimeout(done, ms));

async function check(browser, name, options, native) {
  const context = await browser.newContext(options), page = await context.newPage();
  page.setDefaultTimeout(8000);
  const errors = [], sent = [];
  let documents = 0;
  page.on('pageerror', e => errors.push(e.stack));
  page.on('request', r => {
    if (r.isNavigationRequest() && r.frame() === page.mainFrame()) documents++;
    if (r.method() === 'POST' && !/sync|push/.test(r.url())) sent.push(r.postData());
  });
  if (native) await page.addInitScript(soft => {
    window.ReactNativeWebView = { postMessage() {} }; window.paceforgeNativeRefresh = 2;
    if (soft) window.paceforgeNativeSoft = 1;
  }, native === 'new');
  await page.goto(base + PLAN, { waitUntil: 'networkidle' });
  documents = 0;
  const chip = value => page.locator(`[name=moments][value=${value}]`);
  const tap = value => page.locator('.pf-coach-moments label', { has: page.locator(`[value=${value}]`) }).click();
  const chosen = () => page.locator('[name=moments]:checked').evaluateAll(all => all.map(i => i.value).join());
  const kept = async () => { await page.goto(base + PLAN, { waitUntil: 'networkidle' }); return chosen(); };
  const [am, noon, pm] = await page.locator('[name=moments]').evaluateAll(all => all.map(i => i.value));
  if (await chosen() !== [am, noon, pm].join()) {   // from a former run
    for (const v of [am, noon, pm]) if (!await chip(v).isChecked()) await tap(v);
    await sleep(600);
  }

  // two taps on a slow network: both shown at once, both kept, the page left as it is
  let status = null;
  await page.route('**/coaching/agenda/moments', async r => { await sleep(SLOW); if (status) await r.fulfill({ status, body: '' }); else await r.continue(); });
  await page.evaluate(() => { document.getElementById('main-content').dataset.mark = 'same'; });
  sent.length = 0;
  const began = Date.now();
  await tap(am); assert.equal(await chosen(), [noon, pm].join());
  await tap(noon); assert.equal(await chosen(), pm);
  assert.ok(Date.now() - began < SLOW, `${name}: a tap waited for the server`);
  await sleep(2 * SLOW + 800);
  assert.equal(sent.length, 2, `${name}: ${sent}`);
  assert.equal(await chosen(), pm);
  assert.equal(await page.locator('#main-content').getAttribute('data-mark'), 'same', `${name}: the page was drawn again`);
  assert.equal(documents, 0);
  assert.equal(await page.locator('.pf-page-bar').count(), 0);
  assert.equal(await kept(), pm, `${name}: a tap was lost`);

  // none left: all three, as the server reads it
  await tap(pm); assert.equal(await chosen(), [am, noon, pm].join());
  await sleep(SLOW + 600);
  assert.equal(await kept(), [am, noon, pm].join());

  // the site between two versions: sent again by itself
  status = 502; await tap(am); await sleep(SLOW + 300); status = null; await sleep(2 * SLOW + 1500);
  assert.equal(await kept(), [noon, pm].join(), `${name}: lost during a deployment`);

  // refused: said, and the page read again shows what is true
  status = 422; await tap(noon);
  await page.getByText('Impossible d’enregistrer').waitFor();
  await page.waitForFunction(want => [...document.querySelectorAll('[name=moments]:checked')].map(i => i.value).join() === want, [noon, pm].join());
  status = null; await sleep(300);
  await tap(am); await sleep(SLOW + 600);

  // a switch, there and back
  const form = page.locator('#coach-form-switch'), was = await form.getAttribute('aria-checked');
  await form.click(); assert.notEqual(await form.getAttribute('aria-checked'), was);
  await sleep(600); await kept();
  assert.notEqual(await form.getAttribute('aria-checked'), was, `${name}: the switch was not kept`);
  await form.click(); await sleep(600); await kept();
  assert.equal(await form.getAttribute('aria-checked'), was);

  // Réglages › Notifications: a list and a switch
  await page.goto(base + '/settings', { waitUntil: 'networkidle' });
  const hour = page.locator('#notif-matin'), before = await hour.inputValue(), off = page.locator('#notif-ressenti');
  const felt = await off.getAttribute('aria-checked');
  await hour.selectOption('off'); await off.click(); await sleep(600);
  await page.reload({ waitUntil: 'networkidle' });
  assert.equal(await hour.inputValue(), 'off'); assert.notEqual(await off.getAttribute('aria-checked'), felt);
  await hour.selectOption(before); await off.click(); await sleep(600);
  assert.deepEqual(errors, [], name);
  await context.close();
  console.log('ok', name);
}

(async () => {
  const browser = await playwright[process.env.PF_BROWSER || 'chromium'].launch();
  const phone = devices['iPhone 13'], android = devices['Pixel 7'];
  await check(browser, 'computer', { viewport: { width: 1280, height: 900 } });
  await check(browser, 'iPhone, Safari', phone);
  await check(browser, 'iPhone, the app', phone, 'new');
  await check(browser, 'Android, the app', android, 'new');
  await check(browser, 'an app installed before', phone, 'old');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
