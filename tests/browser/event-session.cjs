// An event the athlete comes to is one block of the calendar, under its own name (docs/coaching.md › « Les événements »).
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/event-session.cjs (PF_EVENTS_SCREENSHOTS: a folder for the pictures)
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961', out = process.env.PF_EVENTS_SCREENSHOTS;
const NAME = 'Pouet';

(async () => {
  const browser = await chromium.launch(), errors = [];
  const native = () => { window.ReactNativeWebView = { postMessage: () => {} };
    new MutationObserver(() => document.documentElement && document.documentElement.classList.add('pf-native-refresh', 'pf-native-coaching', 'pf-native-settings', 'pf-native-compact')).observe(document, { childList: true, subtree: true }); };
  const kinds = { iphone: [393, 852, true], android: [412, 915, true], ordinateur: [1280, 900, false] };
  let url, made = false;
  for (const [kind, [width, height, phone]] of Object.entries(kinds)) {
    const context = await browser.newContext({ viewport: { width, height }, hasTouch: phone, deviceScaleFactor: out ? 2 : 1, colorScheme: 'dark' });
    if (phone) await context.addInitScript(native);
    const page = await context.newPage(); page.setDefaultTimeout(8000);
    page.on('pageerror', e => errors.push(kind + ': ' + e.message));
    if (!made) {
      await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
      const iso = await page.evaluate(() => { const today = document.querySelector('.pf-cal-week .is-today, .pf-cal-month .is-today').dataset.day;
        return new Date(Date.parse(today) + 9 * 864e5).toISOString().slice(0, 10); });   // next week's Saturday
      await page.goto(base + '/coaching/evenements/nouveau', { waitUntil: 'networkidle' });
      await page.fill('[name=title]', NAME); await page.fill('[name=starts_on]', iso); await page.fill('[name=start_time]', '09:00');
      await page.click('#ev-save'); await page.waitForSelector('#ev-share');
      url = `${base}/coaching?jour=${iso}`; made = true;
    }
    await page.goto(url, { waitUntil: 'networkidle' });
    const week = page.locator('.pf-cal-week .pf-cal-day.is-selected');
    assert.equal(await week.locator('.pf-cal-event').count(), 0, 'not drawn twice');
    assert.equal(await week.locator('.pf-cal-item.is-event').count(), 1);
    assert.equal((await week.locator('.pf-cal-item.is-event .pf-cal-word').textContent()).trim(), NAME);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth); assert.ok(wide <= 0, kind + ' too wide by ' + wide);
    if (out) await page.screenshot({ path: `${out}/${kind}.png`, fullPage: true });
    if (phone) {   // the block opens the session, which leads to the event's page
      await week.locator('.pf-cal-item.is-event').tap();
      await page.locator('.pf-cal-session.is-open > .pf-cal-sbody').waitFor();
      if (out) await page.screenshot({ path: `${out}/${kind}-ouverte.png` });
    }
    await page.getByRole('link', { name: 'Voir l’événement' }).click();
    await page.waitForURL(/\/coaching\/evenements\/\d+/);
    await context.close();
  }
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('event-session: ok');
})().catch(e => { console.error(e); process.exit(1); });
