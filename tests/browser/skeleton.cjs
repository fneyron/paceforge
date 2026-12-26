// The page to come drawn in grey (static/js/tab-navigation.js › draw, docs/navigation.md › « L’attente »): never for a
// page that comes at once, over the page shown once the wait lasts, gone when the page is there; the app's own before
// its first page keeps the same check in tests/browser/native/check.cjs (« Chargement de PaceForge »).
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/skeleton.cjs   (PF_SHOTS=dir keeps captures; PF_WEBKIT=1 adds an
// iPhone with Safari's engine)
const { chromium, webkit, devices } = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961', shots = process.env.PF_SHOTS;

async function walk(browser, name, options) {
  const context = await browser.newContext(options), page = await context.newPage();
  page.setDefaultTimeout(8000);
  const errors = [], documents = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (r.isNavigationRequest() && r.frame() === page.mainFrame()) documents.push(r.url()); });
  let delay = 0;
  await page.route(url => /\/(settings|simulator|coaching|sante)$/.test(new URL(url).pathname), async route => {
    if (delay && route.request().resourceType() !== 'document') await new Promise(next => setTimeout(next, delay));
    await route.continue();
  });
  await page.goto(base + '/sante', { waitUntil: 'networkidle' });
  // the grey drawing ever in the document, even for one frame
  await page.evaluate(() => {
    window.skelSeen = 0;
    new MutationObserver(list => list.forEach(m => m.addedNodes.forEach(n => { if (n.classList && n.classList.contains('pf-skel')) window.skelSeen++; })))
      .observe(document.body, { childList: true });
  });
  const go = to => page.evaluate(to => { void window.paceforgeTabs.navigate(to); }, to);
  const there = to => page.waitForFunction(to => location.pathname === to && !document.querySelector('.pf-skel') && !document.querySelector('.pf-page-bar'), to);

  // a page that comes at once: nothing grey
  await go('/settings'); await there('/settings');
  assert.equal(await page.evaluate(() => window.skelSeen), 0, name + ': a page that comes at once shows no skeleton');

  // a page that takes time: its shape over the page shown, which stays under it; then the page, and nothing left
  delay = 1500;
  for (const [to, shape] of [['/simulator', '.pf-skel-card'], ['/coaching', '.pf-skel-week'], ['/sante', '.pf-skel-rings']]) {
    await page.evaluate(() => { window.paceforgeTabs.invalidate(); window.skelSeen = 0; });
    const from = await page.evaluate(() => location.pathname), began = Date.now();
    await go(to);
    await page.locator('.pf-skel ' + shape).first().waitFor();
    assert.ok(Date.now() - began >= 280, name + ': not before the wait is felt');
    assert.equal(await page.evaluate(() => location.pathname), from, name + ': the page shown stays until the next is there');
    assert.equal(await page.locator('#main-content').count(), 1);
    const box = await page.locator('.pf-skel').boundingBox(), bar = await page.locator('.pf-tabbar').isVisible() ? await page.locator('.pf-tabbar').boundingBox() : null;
    const covered = await page.evaluate(() => { const el = document.elementFromPoint(innerWidth / 2, innerHeight / 2); return !!el.closest('.pf-skel'); });
    assert.ok(covered, name + ': the drawing covers the page');
    if (bar) assert.equal(await page.evaluate(() => !!document.elementFromPoint(innerWidth / 2, innerHeight - 20).closest('.pf-tabbar')), true, name + ': the tab bar stays over it');
    assert.equal(await page.evaluate(to => Array.from(document.querySelectorAll('.pf-tabbar a[aria-current], .pf-nav a[aria-current]')).every(a => new URL(a.href).pathname === to), to), true, name + ': its tab is lit with it');
    await page.waitForTimeout(150);
    assert.ok(box.width <= (options.viewport.width + 1), name + ': no wider than the screen');
    if (shots) await page.screenshot({ path: `${shots}/${name}-${to.slice(1)}.png` });
    await there(to);
    assert.equal(await page.evaluate(() => window.skelSeen), 1, name + ': one drawing, removed');
  }
  // left before it came (another page asked): the drawing does not stay over the page that took its place
  await page.evaluate(() => window.paceforgeTabs.invalidate());
  await go('/simulator'); await page.locator('.pf-skel').waitFor();
  delay = 0;
  await page.evaluate(() => window.paceforgeTabs.cancel());
  assert.equal(await page.locator('.pf-skel').count(), 0, name + ': a wait given up leaves nothing grey');
  assert.equal(await page.evaluate(() => Array.from(document.querySelectorAll('.pf-tabbar a[aria-current], .pf-nav a[aria-current]')).every(a => new URL(a.href).pathname === location.pathname)), true, name + ': the tab of the page that stays is lit again');
  assert.deepEqual(documents.length, 1, name + ': one document');
  assert.deepEqual(errors, [], name);
  await context.close();
  console.log('ok ' + name);
}

(async () => {
  const browser = await chromium.launch();
  try {
    await walk(browser, 'telephone', { viewport: { width: 393, height: 852 }, deviceScaleFactor: shots ? 2 : 1, isMobile: true, hasTouch: true });
    await walk(browser, 'telephone-sombre', { viewport: { width: 393, height: 852 }, deviceScaleFactor: shots ? 2 : 1, isMobile: true, hasTouch: true, colorScheme: 'dark' });
    await walk(browser, 'ordinateur', { viewport: { width: 1280, height: 800 }, deviceScaleFactor: shots ? 2 : 1 });
  } finally { await browser.close(); }
  if (process.env.PF_WEBKIT === '1') {
    const safari = await webkit.launch();
    try { await walk(safari, 'iphone', { ...devices['iPhone 15'], viewport: { width: 393, height: 659 } }); } finally { await safari.close(); }
  }
})().catch(error => { console.error(error); process.exit(1); });
