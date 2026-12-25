// The athlete's photo at the top (owner, 25 Dec 2026): in the app the way to Réglages on every tab, in a browser the
// top bar's. Its initial when the photo does not load. Then Réglages: the first name saved, the password changed, the phone's health to connect.
// Start: python -m uvicorn tests.browser.preview_app:app --host 127.0.0.1 --port 8960
// Run with Playwright installed: node tests/browser/profile-photo.cjs
// On a computer, an Android phone and an iPhone (WebKit; PF_BROWSERS=ordinateur,android without it).
// PF_SCREENSHOTS: a folder for one picture of Santé and one of Réglages each.
const playwright = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8960';
const { devices } = playwright;
const PLACES = { ordinateur: ['chromium', { viewport: { width: 1280, height: 900 } }], android: ['chromium', devices['Pixel 7']],
  iphone: ['webkit', devices['iPhone 15']] };
const shell = /export const appShellScript = `([^`]+)`;/.exec(
  fs.readFileSync(path.resolve(__dirname, '../../mobile/src/navigation.ts'), 'utf8'))[1]
  .split('${JSON.stringify(ORIGIN)}').join(JSON.stringify(base));
const PHOTO = 'https://photo.example/photo.svg';
const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#78aad2"/><circle cx="5" cy="4" r="2" fill="#e1b496"/><circle cx="5" cy="10" r="4" fill="#d24632"/></svg>';
async function run(name) {
  const [engine, options] = PLACES[name], app = name !== 'ordinateur';
  const browser = await playwright[engine].launch();
  for (const loads of [true, false]) {
    const context = await browser.newContext(options), page = await context.newPage(), errors = [];
    // WebKit writes « Fetch API cannot load … due to access control checks » in its console when a page is left while a
    // tab is read ahead (tab-navigation.js catches that request's refusal): Playwright hands that line over as a page
    // error, though no script failed and no page hears it (one run in three in CI, 25 Dec 2026)
    page.on('pageerror', e => { if (!/ due to access control checks\.$/.test(e.message)) errors.push(e.message); });
    await page.route(PHOTO, route => loads ? route.fulfill({ contentType: 'image/svg+xml', body: svg }) : route.fulfill({ status: 404 }));
    // the preview's athlete has no photo: the one a linked Strava gives, put where the page puts it
    await page.route(url => url.origin === base && /^\/(sante|coaching|simulator|activities|settings)$/.test(url.pathname), async route => {
      const answer = await route.fetch(), html = await answer.text();
      await route.fulfill({ response: answer, body: html.replace(/(<span class="pf-photo [^>]*>[^<]*)(<\/span>)/g,
        `$1<img src="${PHOTO}" alt="" onerror="this.remove()">$2`) });
    });
    if (app) await page.addInitScript({ content: `window.ReactNativeWebView = { postMessage() {} };
      (function () { var go = function () { ${shell} }; if (document.documentElement) go(); else new MutationObserver(function (_, o) {
        if (document.documentElement) { o.disconnect(); go(); } }).observe(document, { childList: true }); })();` });
    const at = app ? '.pf-app-settings' : '.pf-top .pf-avatar';
    for (const tab of ['/sante', '/coaching', '/simulator', '/activities']) {
      await page.goto(base + tab, { waitUntil: 'networkidle' });
      const entry = page.locator(at);
      assert.equal(await entry.count(), 1, `${tab}: one way to Réglages`);
      assert.ok(await entry.isVisible(), tab);
      assert.equal(await entry.getAttribute('aria-label'), 'Réglages');
      const box = await entry.boundingBox();
      assert.ok(box.x + box.width <= page.viewportSize().width && box.y < 60, `${tab}: at the top, whole`);
      if (app) assert.ok(box.width >= 44 && box.height >= 44, `${tab}: a finger's size`);
      assert.equal(await entry.locator('img').count(), loads ? 1 : 0, tab);
      if (loads) assert.ok(await entry.locator('img').evaluate(i => i.naturalWidth > 0), `${tab}: the photo is drawn`);
      else assert.equal((await entry.innerText()).trim(), 'C');
      if (loads && tab === '/sante' && process.env.PF_SCREENSHOTS) await page.screenshot({ path: `${process.env.PF_SCREENSHOTS}/${name}-sante.png` });
    }
    await page.goto(base + '/settings', { waitUntil: 'networkidle' });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'nothing wider than the screen');
    if (loads && process.env.PF_SCREENSHOTS) await page.screenshot({ path: `${process.env.PF_SCREENSHOTS}/${name}-reglages.png`, fullPage: true });
    await page.locator('#apple-sante > summary').click();
    assert.equal(await page.locator('#apple-sante a[href="/mobile/devices"]').isVisible(), app, 'the app connects from the row');
    assert.equal(await page.locator('#apple-sante').getByText('Installe l’app').isVisible(), !app);
    const save = page.locator('[data-profile-save]');
    assert.equal(await save.isVisible(), false);
    await page.fill('#firstname', 'Camille');
    assert.ok(await save.isVisible());
    await save.click();
    await page.getByText('Réglages enregistrés.').waitFor();
    assert.equal(await page.inputValue('#firstname'), 'Camille');
    if (loads) {  // « Mot de passe »: refused, then changed (to itself: the next run signs in with it too)
      const row = page.locator('#password');
      for (const [current, said] of [['pas-le-bon', 'Mot de passe actuel incorrect.'], ['preview-password', 'Mot de passe changé.']]) {
        if (!await row.evaluate(d => d.open)) await row.locator('summary').click();
        await page.fill('#pw-current', current);
        await page.fill('#pw-new', 'preview-password');
        if (current === 'pas-le-bon') {  // the eye: what was typed can be read, then hidden again
          const eye = row.locator('#pw-new + .pf-pw-eye');
          await eye.click();
          assert.equal(await page.getAttribute('#pw-new', 'type'), 'text', 'the eye shows what was typed');
          const [field, box] = [await page.locator('#pw-new').boundingBox(), await eye.boundingBox()];
          assert.ok(box.width >= 44 && box.height >= 44 && box.x + box.width <= field.x + field.width + 1, 'the eye, a full touch target inside its field');
          await eye.click();
          assert.equal(await page.getAttribute('#pw-new', 'type'), 'password');
          await row.getByRole('button', { name: /Mot de passe oublié/ }).waitFor();
        }
        if (current === 'pas-le-bon' && process.env.PF_SCREENSHOTS) await row.screenshot({ path: `${process.env.PF_SCREENSHOTS}/${name}-mot-de-passe.png` });
        await row.getByRole('button', { name: 'Changer' }).click();
        await row.getByText(said).waitFor();
      }
      assert.equal(await page.locator('#pw-current').count(), 0, 'done: no form left');
    }
    assert.deepEqual(errors, []);
    await context.close();
  }
  await browser.close();
  console.log(`the photo and the profile (${name}): ok`);
}
(async () => {
  for (const name of (process.env.PF_BROWSERS || 'ordinateur,android,iphone').split(',')) await run(name);
})().catch(e => { console.error(e); process.exit(1); });
