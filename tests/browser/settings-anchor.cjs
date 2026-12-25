// Réglages opened again by the app after a form of its own (« Déconnecter » ends on /settings#official-wahoo): the page
// answers for the address asked, without that anchor. The app took it for another page and kept its loader over it for
// ever, on both phones (static/js/tab-navigation.js; Android walk of 25 Dec 2026). Installed apps are mended by the page.
// Start: python -m uvicorn tests.browser.preview_app:app --host 127.0.0.1 --port 8960
// Run with Playwright installed: node tests/browser/settings-anchor.cjs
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
  const page = await browser.newPage(options);
  await page.addInitScript(() => {
    window.said = []; window.paceforgeNativeSoft = true;
    window.ReactNativeWebView = { postMessage: text => window.said.push(JSON.parse(text)) };
  });
  await page.goto(base + '/settings#strava', { waitUntil: 'networkidle' });
  await page.evaluate(url => window.paceforgeTabs.navigate(url, 'un'), base + '/settings?app_nav=1');
  const answer = await page.evaluate(() => window.said.find(m => m.type === 'tab-navigation'));
  assert.equal(answer.status, 'ready'); assert.equal(new URL(answer.page_url).hash, '', 'the anchor of the last form is gone');
  assert.ok(await page.getByText('Connexions', { exact: true }).first().isVisible());
  await browser.close();
  console.log(`Réglages opened again after a form (${name}): ok`);
}
(async () => {
  for (const name of (process.env.PF_BROWSERS || 'ordinateur,android,iphone').split(',')) await run(name);
})().catch(error => { console.error(error); process.exit(1); });
