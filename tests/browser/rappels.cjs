// A reminder tapped (docs/notifications.md › « Les relances »): the session asked for again opens the day's session
// (tests/browser/notification.cjs), a race coming opens its page, through /coaching as the installed apps ask it.
// Start: python -m uvicorn tests.browser.preview_app:app --host 127.0.0.1 --port 8960
// Run with Playwright installed: node tests/browser/rappels.cjs
// On a computer, an Android phone and an iPhone (WebKit; PF_BROWSERS=ordinateur,android without it).
const playwright = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8960';
const out = process.env.PF_RAPPELS_SCREENSHOTS;
const { devices } = playwright;
const PLACES = { ordinateur: ['chromium', { viewport: { width: 1280, height: 900 } }], android: ['chromium', devices['Pixel 7']],
  iphone: ['webkit', devices['iPhone 15']] };
async function run(name) {
  const [engine, options] = PLACES[name];
  const browser = await playwright[engine].launch();
  const page = await browser.newPage(options), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(`${base}/coaching?ouvrir=${encodeURIComponent('/simulator/routes/1')}`, { waitUntil: 'networkidle' });
  assert.equal(new URL(page.url()).pathname, '/simulator/routes/1', 'the race page');
  assert.match(await page.locator('h1').first().innerText(), /Course test UX/);
  if (out) await page.screenshot({ path: `${out}/course-${name}.png` });
  await page.goto(`${base}/coaching?ouvrir=${encodeURIComponent('/simulator/routes/1/../../settings/x')}`, { waitUntil: 'networkidle' });
  assert.equal(new URL(page.url()).pathname, '/coaching', 'nothing but a page a notification may open');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log(`a race reminder tapped (${name}): ok`);
}
(async () => {
  for (const name of (process.env.PF_BROWSERS || 'ordinateur,android,iphone').split(',')) await run(name);
})().catch(e => { console.error(e); process.exit(1); });
