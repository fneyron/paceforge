// Coaching › Classement entre amis (docs/classement.md): the ranking read at a glance on a phone (the iPhone's and
// Android's app) and a computer, an invitation accepted, a friend encouraged, the link sent, Coaching's line, the way
// back. Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/friends.cjs (PF_BROWSER=webkit: Safari's engine;
// PF_FRIENDS_SCREENSHOTS=<folder>: the screens kept)
const playwright = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961', out = process.env.PF_FRIENDS_SCREENSHOTS;
const post = path => fetch(base + path, { method: 'POST' }).then(r => r.json());

(async () => {
  const browser = await playwright[process.env.PF_BROWSER || 'chromium'].launch(), errors = [];
  const open = async (kind, init, dark) => {
    const context = await browser.newContext({ colorScheme: dark ? 'dark' : 'light', ...(kind === 'ordinateur' ? { viewport: { width: 1280, height: 900 }, deviceScaleFactor: out ? 2 : 1 }
      : { viewport: { width: 393, height: 852 }, hasTouch: true, deviceScaleFactor: out ? 2 : 1 }) });
    await context.addInitScript(init); const page = await context.newPage(); page.setDefaultTimeout(8000);
    page.on('pageerror', e => errors.push(kind + ': ' + e.message)); return page;
  };
  const native = () => { window.sent = []; window.ReactNativeWebView = { postMessage: m => window.sent.push(JSON.parse(m)) };
    new MutationObserver(() => document.documentElement && document.documentElement.classList.add('pf-native-refresh', 'pf-native-coaching', 'pf-native-settings', 'pf-native-compact')).observe(document, { childList: true, subtree: true }); };
  const phones = {
    iphone: `(${native})(); Object.defineProperty(navigator, 'share', { value: async d => { window.shared = d; } });`,
    android: `(${native})(); window.paceforgeNativeShare = 1; Object.defineProperty(navigator, 'share', { value: undefined });`,
    ordinateur: `Object.defineProperty(navigator, 'share', { value: undefined }); Object.defineProperty(navigator, 'clipboard', { value: { writeText: async t => { window.copied = t; } } });` };
  const shot = async (page, name) => { if (out) await page.screenshot({ path: `${out}/${name}.png`, fullPage: true }); };
  const fits = async (page, what) => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), what + ': nothing wider than the screen');

  for (const [kind, init] of Object.entries(phones)) {
    // nobody yet: the way in is « + », and inviting comes first
    await post('/__preview/coaching/friends/off');
    const page = await open(kind, init);
    await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
    assert.equal(await page.locator('#coach-friends').count(), 0, 'no friend: no line above the calendar');
    await page.click('#coach-addmenu > summary'); await page.click('#coach-friends-link');
    await page.waitForSelector('#fr-empty');
    assert.equal(await page.locator('#fr-board').count(), 0, 'alone: nothing to rank, inviting is the page');
    await fits(page, kind + ' alone'); await shot(page, kind + '-seul');
    await page.click('#fr-share');
    const link = await page.getAttribute('#fr-share', 'data-share-url');
    assert.match(link, /\/coaching\/amis\/invitation\/[A-Za-z0-9_-]{20,}$/);
    const got = await page.evaluate(() => ({ shared: window.shared, copied: window.copied, sent: (window.sent || []).filter(m => m.type === 'share')[0] }));
    if (kind === 'iphone') assert.ok(got.shared.url === link && /Rejoins-moi sur PaceForge/.test(got.shared.text), JSON.stringify(got));
    if (kind === 'android') assert.ok(got.sent && got.sent.url === link, JSON.stringify(got));
    if (kind === 'ordinateur') { assert.equal(got.copied, link); await page.getByText('Lien copié').first().waitFor(); }

    // four friends and an invitation waiting: Coaching says so first, then the place
    const ids = (await post('/__preview/coaching/friends/on')).ids;
    await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
    assert.match(await page.innerText('#coach-friends'), /1 invitation à répondre/);
    await page.click('#coach-friends'); await page.waitForSelector('#fr-board');
    assert.equal(await page.locator('.pf-fr-row').count(), 5, 'the invitation not accepted is not in the ranking');
    await page.click(`#fr-accept-${ids['ines-amie']}`); await page.waitForSelector(`#fr-row-${ids['ines-amie']}`);
    await page.getByText('C’est parti').first().waitFor();
    const rows = await page.$$eval('.pf-fr-row', els => els.map(el => ({ name: el.querySelector('.pf-fr-who b').textContent, rank: el.querySelector('.pf-fr-rank').textContent.trim(),
      dots: [...el.querySelectorAll('.pf-fr-dots i')].map(i => i.className.replace('is-', '')), run: (el.querySelector('.pf-fr-run') || {}).textContent || '', me: el.classList.contains('is-me') })));
    assert.deepEqual(rows.slice(0, 2).map(r => [r.name, r.rank]), [['Carole D.', '1'], ['Inès B.', '2']], JSON.stringify(rows));  // 3/3 and 1/1 are the same share: the run of weeks puts Carole first
    assert.equal(rows[0].run.trim(), '6'); assert.deepEqual(rows[0].dots, ['held', 'held', 'held']);
    assert.equal(rows[rows.length - 1].name, 'Louis G.'); assert.equal(rows[rows.length - 1].rank, '–');
    assert.equal(rows.filter(r => r.me).length, 1); assert.equal(rows.find(r => r.me).name, 'Toi');
    assert.ok(rows.find(r => r.name === 'Maya R.').dots.includes('missed'));
    const text = await page.innerText('#fr-board');
    assert.ok(!/km|min|Footing|bpm|Strava|Garmin|COROS/i.test(text), 'no distance, duration, session name nor brand: ' + text);
    // every touch target is a finger wide, and nothing spills
    const small = await page.$$eval('.pf-fr-cheer button, #fr-share, #fr-copy', els => els.filter(el => { const r = el.getBoundingClientRect(); return r.width && (r.width < 36 || r.height < 36); }).length);
    assert.equal(small, 0); await fits(page, kind + ' ranking'); await shot(page, kind + '-classement');
    // « Encourager », once a day
    await page.click(`#fr-cheer-${ids.carole}`); await page.getByText('Encouragement envoyé').first().waitFor();
    await page.click(`#fr-cheer-${ids.carole}`); await page.getByText('Déjà encouragé').first().waitFor();
    // the way back leads to Coaching, whose line now says the place
    await page.click('.pf-back'); await page.waitForSelector('#coach-friends');
    assert.match(await page.innerText('#coach-friends'), /\d+e? ?r? sur 5 cette semaine|1er sur 5 cette semaine/);
    await fits(page, kind + ' coaching'); await shot(page, kind + '-coaching');
    // « Retirer » asks first, and ends it
    await page.click('#coach-friends'); await page.click('#fr-manage > summary');
    page.once('dialog', d => d.accept()); await page.click(`#fr-remove-${ids.maya}`);
    await page.waitForFunction(id => !document.getElementById('fr-row-' + id), ids.maya);
    await page.context().close();
  }

  // dark, and the invitation page signed out
  const dark = await open('iphone', phones.iphone, true);
  await post('/__preview/coaching/friends/on');
  await dark.goto(base + '/coaching/amis', { waitUntil: 'networkidle' }); await shot(dark, 'iphone-sombre');
  await dark.context().close();
  await post('/__preview/coaching/friends/off');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('friends: ok');
})().catch(e => { console.error(e); process.exit(1); });
