// The phone's push token (docs/notifications.md): signed out then in again the same day, the app hands it over again,
// so that « C'était comment ? » still reaches this phone (owner, 25 Dec 2026).
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/push-token.cjs (PF_BROWSER=webkit: the iPhone's engine)
const playwright = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961';
const TOKEN = 'ExponentPushToken[abcdefghij0123456789]';

(async () => {
  const browser = await playwright[process.env.PF_BROWSER || 'chromium'].launch();
  for (const platform of ['ios', 'android', null]) {  // null: a browser, no app around the page
    const context = await browser.newContext({ viewport: { width: 393, height: 852 }, isMobile: true, hasTouch: true });
    const page = await context.newPage(), sent = [], errors = []; page.setDefaultTimeout(8000);
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (r.url().endsWith('/coaching/push')) sent.push(r.postDataJSON()); });
    // App.tsx: the week's sessions received, the token goes back to the page (src/reminders.pushScript)
    if (platform) await page.addInitScript(([token, os]) => {
      window.ReactNativeWebView = { postMessage: raw => {
        if (JSON.parse(raw).type === 'coaching-reminders') setTimeout(() => window.paceforgePush(token, os, 'matin'), 0);
      } };
    }, [TOKEN, platform]);
    const open = async path => { await page.goto(base + path, { waitUntil: 'networkidle' }); };
    await open('/coaching');
    if (!platform) { assert.equal(sent.length, 0); assert.deepEqual(errors, []); await context.close(); continue; }
    assert.deepEqual(sent, [{ token: TOKEN, platform, morning: true }]);
    await open('/coaching');
    assert.equal(sent.length, 1, 'not at every page');
    await open('/auth/login');
    await open('/coaching');
    assert.equal(sent.length, 2, `${platform}: signed in again the same day, the token is handed over again`);
    assert.deepEqual(errors, []);
    await context.close();
  }
  await browser.close();
  console.log('Push token: handed over again after a new sign-in.');
})().catch(e => { console.error(e); process.exit(1); });
