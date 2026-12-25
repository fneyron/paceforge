// An event's « Inviter » (docs/evenements.md): the people picked together, the link sent by the phone's share sheet, by
// Android's app, or copied where neither exists (Android's WebView refuses navigator.clipboard).
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/events-invite.cjs (PF_BROWSER=webkit: Safari's engine)
const playwright = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961', out = process.env.PF_EVENTS_SCREENSHOTS;
const day = n => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);

(async () => {
  const browser = await playwright[process.env.PF_BROWSER || 'chromium'].launch(), errors = [];
  const open = async (kind, init) => {
    const context = await browser.newContext(kind === 'ordinateur' ? { viewport: { width: 1280, height: 900 }, deviceScaleFactor: out ? 2 : 1 }
      : { viewport: { width: 393, height: 852 }, hasTouch: true, deviceScaleFactor: out ? 2 : 1 });
    await context.addInitScript(init); const page = await context.newPage(); page.setDefaultTimeout(8000);
    page.on('pageerror', e => errors.push(kind + ': ' + e.message)); return page;
  };
  const native = () => { window.sent = []; window.ReactNativeWebView = { postMessage: m => window.sent.push(JSON.parse(m)) };
    new MutationObserver(() => document.documentElement && document.documentElement.classList.add('pf-native-refresh', 'pf-native-coaching', 'pf-native-settings', 'pf-native-compact')).observe(document, { childList: true, subtree: true }); };
  const noClipboard = () => { Object.defineProperty(navigator, 'clipboard', { value: { writeText: () => Promise.reject(new Error('denied')) } }); document.execCommand = c => { window.copied = c === 'copy' && document.activeElement.value; return true; }; };
  const phones = {
    iphone: `(${native})(); Object.defineProperty(navigator, 'share', { value: async d => { window.shared = d; } });`,
    android: `(${native})(); window.paceforgeNativeShare = 1; Object.defineProperty(navigator, 'share', { value: undefined });`,
    'android-avant': `(${native})(); Object.defineProperty(navigator, 'share', { value: undefined }); (${noClipboard})();`,
    ordinateur: `Object.defineProperty(navigator, 'share', { value: undefined }); Object.defineProperty(navigator, 'clipboard', { value: { writeText: async t => { window.copied = t; } } });` };
  for (const [kind, init] of Object.entries(phones)) {
    const page = await open(kind, init);
    await page.goto(base + '/coaching/evenements/nouveau', { waitUntil: 'networkidle' });
    await page.fill('[name=title]', 'Sortie ' + kind); await page.fill('[name=starts_on]', day(9)); await page.fill('[name=place]', 'Parking du lac');
    await page.click('#ev-save'); await page.waitForSelector('#ev-share');
    assert.ok(await page.evaluate(() => document.getElementById('inviter').compareDocumentPosition(document.getElementById('reponse')) & 4), 'alone: inviting comes first');
    await page.click('#ev-share');
    const link = await page.getAttribute('#ev-share', 'data-share-url');
    const got = await page.evaluate(() => ({ shared: window.shared, copied: window.copied, sent: (window.sent || []).filter(m => m.type === 'share')[0] }));
    if (kind === 'iphone') assert.ok(got.shared.url === link && /^Sortie iphone, .*Parking du lac\. Tu viens \?$/.test(got.shared.text), JSON.stringify(got));
    if (kind === 'android') assert.ok(got.sent && got.sent.url === link && /Tu viens \?$/.test(got.sent.text), JSON.stringify(got));
    if (kind === 'android-avant' || kind === 'ordinateur') { assert.equal(got.copied, link); await page.getByText('Lien copié').first().waitFor(); }
    assert.equal(await page.locator('#ev-invite-ok').isVisible(), false, 'nobody picked: no button');
    const picks = page.locator('.pf-ev-pick'), n = Math.min(2, await picks.count()); assert.ok(n > 0);
    for (let i = 0; i < n; i++) await picks.nth(i).click();
    assert.equal(await page.locator('#ev-invite-ok').textContent(), n > 1 ? 'Inviter 2 personnes' : 'Inviter');
    if (out) await page.screenshot({ path: `${out}/${kind}-inviter.png`, fullPage: true });
    await page.click('#ev-invite-ok'); await page.locator('.pf-ev-note', { hasText: n > 1 ? '2 invitations envoyées' : 'Invitation envoyée' }).waitFor();
    assert.equal(await page.locator('.pf-ev-face.is-attente').count(), n);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth); assert.ok(wide <= 0, kind + ' too wide by ' + wide);
    await page.locator('.pf-ev-member > summary').first().click();
    await page.getByRole('button', { name: 'Retirer', exact: true }).first().waitFor();
    if (out) await page.screenshot({ path: `${out}/${kind}-invites.png`, fullPage: true });
    await page.context().close();
  }
  assert.deepEqual(errors, []);
  await browser.close(); console.log('events-invite: ok');
})().catch(e => { console.error(e); process.exit(1); });
