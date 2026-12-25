// What goes wrong on a page is told by itself (static/js/problems.js, docs/problemes.md).
// Start: python -m uvicorn tests.browser.preview_app:app --host 127.0.0.1 --port 8960
// Run with Playwright installed: node tests/browser/problems.cjs
// On a computer, an Android phone and an iPhone (WebKit; PF_BROWSERS=ordinateur,android without it).
const playwright = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8960';
const { devices } = playwright;
const PLACES = { ordinateur: ['chromium', { viewport: { width: 1280, height: 900 } }], android: ['chromium', devices['Pixel 7']],
  iphone: ['webkit', devices['iPhone 15']] };
async function run(name) {
  const [engine, options] = PLACES[name];
  const browser = await playwright[engine].launch();
  const page = await browser.newPage(options), told = [];
  await page.route('**/api/problems', route => { told.push(route.request().postDataJSON()); return route.fulfill({ status: 204 }); });
  await page.route('**/mobile/connections?**', route => route.fulfill({ status: 400, body: '{}' }));
  await page.route('**/coupure', route => route.fulfill({ status: 502 }));
  const after = async (what, count) => { await what(); await page.waitForTimeout(150); return told.splice(0).slice(0, count ?? 9); };
  await page.goto(base + '/settings', { waitUntil: 'networkidle' });
  assert.deepEqual(told, [], 'a healthy page tells nothing');
  const fail = message => page.evaluate(m => { const s = document.createElement('script'); s.textContent = `setTimeout(() => { throw new TypeError(${JSON.stringify(m)}); })`; document.body.append(s); }, message);
  const [script] = await after(() => fail('x is not a function'));
  assert.equal(script.kind, 'script'); assert.match(script.message, /x is not a function/); assert.equal(script.screen, '/settings');
  assert.deepEqual(await after(() => fail('x is not a function')), [], 'once a page');
  assert.deepEqual(await after(() => fail('ResizeObserver loop completed')), [], 'not a failure');
  // the app's own request, as mobile/src/bridge.ts asks it in the page
  const [check] = await after(() => page.evaluate(() => fetch('/mobile/connections?nonce=a&provider=garmin&action=link', { method: 'POST' })));
  assert.deepEqual([check.kind, check.brand, check.screen], ['ecran', 'garmin', '/mobile/connections']);
  const [cut] = await after(() => page.evaluate(() => fetch('/coupure')));
  assert.equal(cut.kind, 'reseau');
  // a request the page itself gives up is still refused to its caller, and tells nothing
  assert.equal(await page.evaluate(() => { const c = new AbortController(); const r = fetch('/health', { signal: c.signal }).catch(e => e.name); c.abort(); return r; }), 'AbortError');
  assert.deepEqual(told, []);
  const tap = await after(() => page.evaluate(() => { const a = document.createElement('a'); a.href = '/connect/garmin'; a.onclick = e => e.preventDefault(); document.body.append(a); a.click(); }));
  assert.deepEqual(tap, [{ kind: 'touche', brand: 'garmin' }]);
  await browser.close();
  console.log(`problems told by the page (${name}): ok`);
}
(async () => {
  for (const name of (process.env.PF_BROWSERS || 'ordinateur,android,iphone').split(',')) await run(name);
})().catch(e => { console.error(e); process.exit(1); });
