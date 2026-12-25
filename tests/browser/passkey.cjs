/* Signing in without a password (docs/connexion-sans-mot-de-passe.md), on a computer and an Android phone with
   Chrome's virtual device, and what Safari's engine and the two apps draw. preview_app on localhost, its BASE_URL too:
     BASE_URL=http://localhost:8960 python -m uvicorn tests.browser.preview_app:app --host 127.0.0.1 --port 8960
     PF_SCREENSHOTS=dir node tests/browser/passkey.cjs */
const assert = require('node:assert/strict');
const { chromium, webkit, devices } = require('playwright');
const quick = 8000;
const base = process.env.PF_PREVIEW || 'http://localhost:8960', out = process.env.PF_SCREENSHOTS;
const shot = (page, name) => out && page.screenshot({ path: `${out}/passkey-${name}.png` });

async function device(context, page) {
  const cdp = await context.newCDPSession(page);
  await cdp.send('WebAuthn.enable');
  const { authenticatorId } = await cdp.send('WebAuthn.addVirtualAuthenticator', { options: { protocol: 'ctap2', transport: 'internal',
    hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: false } });
  return on => cdp.send('WebAuthn.setAutomaticPresenceSimulation', { authenticatorId, enabled: on });
}
// what the app says of itself comes after the page's own scripts: Android's WebView, on the emulator (25 Dec 2026)
const native = signIn => `window.ReactNativeWebView = { postMessage() {} }; ${signIn ? `addEventListener('load', () => {
  window.paceforgeNativeSignIn = 1; document.documentElement.classList.add('pf-native-signin'); });` : ''}`;

(async () => {
  const chrome = await chromium.launch();
  for (const [name, options] of [['ordinateur', { viewport: { width: 1280, height: 900 } }], ['android', devices['Pixel 7']]]) {
    const context = await chrome.newContext(options); context.setDefaultTimeout(quick); const page = await context.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    const touch = await device(context, page);
    await page.goto(base + '/settings#passkeys');
    const row = page.locator('#passkeys');
    assert.match(await row.locator('summary').innerText(), /Sans mot de passe\s*Non activé/);
    await shot(page, `${name}-reglages`);
    await touch(true);
    await row.getByRole('button', { name: 'Activer' }).click();
    await row.getByRole('button', { name: /^Retirer/ }).waitFor();
    await touch(false);
    await page.goto(base + '/settings#passkeys');
    await page.locator('#passkeys').getByRole('button', { name: /^Retirer/ }).waitFor();
    await shot(page, `${name}-active`);
    await page.locator('#passkeys').getByRole('button', { name: 'Ajouter cet appareil' }).click();
    await page.waitForTimeout(300);

    await page.goto(base + '/auth/login');
    const button = page.locator('[data-passkey-login] button');
    await button.waitFor();
    if (name === 'android') assert.match(await button.innerText(), /ton empreinte/);
    await shot(page, `${name}-connexion`);
    await touch(true);
    await button.click();
    await page.waitForURL(base + '/sante');

    // the app's sheet: the same passkey, then back to the app by its scheme
    const link = await page.evaluate(() => fetch('/auth/app/begin/passkey', { method: 'POST' }).then(r => r.json()));
    const back = page.waitForRequest(r => r.url().startsWith('paceforge://'), { timeout: 8000 }).then(r => r.url()).catch(() => '');
    const left = new Promise(done => page.on('response', async r => { if (r.url().endsWith('/auth/passkey/login')) done((await r.json()).next); }));
    await page.goto(link.link);
    assert.match(await left, /^paceforge:\/\/signin\?code=/); void back;

    await page.goto(base + '/settings#passkeys');
    await page.locator('#passkeys').getByRole('button', { name: /^Retirer/ }).click();
    await page.locator('#passkeys summary', { hasText: 'Non activé' }).waitFor();
    // removed on the site, still on the device: said, never a dead button
    await touch(false);   // else the virtual device answers the keyboard's offer by itself
    await page.goto(base + '/auth/login');
    await page.locator('[data-passkey-login] button').waitFor();
    await touch(true);
    await page.locator('[data-passkey-login] button').click();
    await page.locator('[data-passkey-error]', { hasText: 'plus liée à un compte' }).waitFor();
    assert.deepEqual(errors, []);
    await context.close();
    console.log(name, 'ok');
  }
  const engines = [['android-app', chrome, devices['Pixel 7']]];
  const safari = process.env.PF_NO_WEBKIT ? null : await webkit.launch();
  if (safari) engines.push(['iphone-app', safari, devices['iPhone 15']]);
  for (const [name, browser, options] of engines) {
    for (const able of [true, false]) {
      const context = await browser.newContext(options), page = await context.newPage(), errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.addInitScript(native(able));
      let asked = '';
      await page.route('**/mobile/signin/**', r => { asked = r.request().url(); return r.fulfill({ status: 204 }); });   // the page stays, as in the app
      for (const [path, box, press] of [['/auth/login', '[data-passkey-login]', ''], ['/settings#passkeys', '#passkeys', 'Activer'],
        ['/auth/login', '[data-identity=apple]', ''], ['/auth/register', '[data-identity=google]', '']]) {
        await page.goto(base + path);
        const place = page.locator(box);
        if (!able) { assert.equal(await place.isVisible(), false, `${name}: an older app offers nothing`); continue; }
        await place.waitFor();
        await shot(page, `${name}${press ? '-reglages' : path.includes('register') ? '-inscription' : '-connexion'}`);
        const identity = (box.match(/identity=(\w+)/) || [])[1];
        await (identity ? place : press ? place.getByRole('button', { name: press }) : place.locator('button')).click();
        for (let i = 0; i < 50 && !asked; i++) await page.waitForTimeout(100);
        assert.match(asked, new RegExp('/mobile/signin/' + (identity || (press ? 'ajouter' : 'passkey'))), `${name}: the page leads the app to the sheet`); asked = '';
      }
      if (able) assert.deepEqual(errors.filter(e => !/Load request cancelled|access control/i.test(e)), []);
      await context.close();
    }
    console.log(name, 'ok');
  }
  if (safari) {   // Safari itself: the page stands whether or not the engine has passkeys
    const context = await safari.newContext(devices['iPhone 15']), page = await context.newPage();
    await page.goto(base + '/auth/login');
    await page.getByRole('button', { name: 'Se connecter', exact: true }).waitFor();
    await page.goto(base + '/mobile/signin/ajouter/compte');
    await page.getByRole('button', { name: 'Continuer' }).waitFor();
    await shot(page, 'iphone-fenetre');
    await context.close();
    await safari.close();
    console.log('iphone ok');
  }
  await chrome.close();
})().catch(e => { console.error(e); process.exit(1); });
