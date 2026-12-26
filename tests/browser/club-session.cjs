// Coaching › « Par blocs »: a club session written as the coach wrote it (owner, 26 Dec 2026) — an effort as a
// distance with its pace, a second one chained in the same repetition (« 8 × (150 m + 600 m) »). The form sums it as
// the server does, the day shows each effort with its target, and « Modifier » opens on what was written.
// Local synthetic preview only:
//   uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/club-session.cjs
// Screenshots (deviceScaleFactor 2) go to PF_CLUB_SCREENSHOTS.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.env.PF_COACHING || 'http://127.0.0.1:8961';
const out = process.env.PF_CLUB_SCREENSHOTS || '/tmp/paceforge-club';

(async () => {
  const fixture = await (await fetch(base + '/__preview/coaching')).json();
  assert.equal(fixture.synthetic, true, 'Never run against a real account');
  await fetch(base + '/__preview/coaching/as/road', { method: 'POST' });
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch();
  for (const [name, viewport] of [['iphone', { width: 393, height: 852 }], ['android', { width: 412, height: 915 }],
    ['ordinateur', { width: 1280, height: 900 }]]) {
    const ctx = await browser.newContext({ viewport, deviceScaleFactor: 2 });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await page.goto(base + '/coaching?ajout=1');
    await page.locator('label[for="coach-add-mode-blocs"]').click();
    const form = page.locator('#coach-add-build');
    await form.locator('[name=name]').fill('Club ' + name);
    await form.locator('[name=reps_1]').selectOption('8');
    await form.locator('[name=effort_1]').selectOption('m150');
    await form.locator('[name=recup_1]').selectOption('0');
    await form.locator('[name=level_1]').selectOption('4');
    await form.locator('[name=pace_1]').fill('2:40');
    await form.locator('.pf-build-more > summary').first().click();
    await form.locator('[name=reps_2]').selectOption('+');
    await form.locator('[name=effort_2]').selectOption('m600');
    await form.locator('[name=recup_2]').selectOption('90');
    await form.locator('[name=level_2]').selectOption('3');
    await form.locator('[name=pace_2]').fill('3:20');
    // the form's 15 + 10 min, 8 × (24 s + 2 min) and 7 recoveries of 1 min 30: 54.7 → 55 min
    assert.equal(await form.locator('.pf-build-total').textContent(), 'Durée totale : 55 min');
    await form.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${out}/constructeur-${name}.png`, fullPage: name !== 'ordinateur' });
    await Promise.all([page.waitForResponse((r) => r.url().includes('/sessions/build') && r.request().method() === 'POST'),
      form.locator('button[type=submit]').click()]);
    await page.waitForLoadState('networkidle');
    assert.ok(!/inconnu|Ajoute au moins/.test(await page.locator('body').innerText()), 'the session is accepted');
    await page.goto(base + '/coaching');
    if (name !== 'ordinateur') {  // the week on a phone: the session opens from its day
      await page.locator('.pf-cal-week-view a.pf-cal-day.is-selected [data-open]').last().click();
      await page.getByText(/puis 600/).locator('visible=true').first().waitFor();
    }
    const body = await page.locator('body').innerText();
    assert.ok(body.includes('Club ' + name), 'the session is on its day');
    assert.match(body, /8 × 150\s*m/);
    assert.match(body, /puis 600\s*m/);
    assert.match(body, /2:40\s*\/km/);
    assert.match(body, /3:20\s*\/km/);
    // « Modifier » › « Par blocs » opens on the two rows as written
    const saved = page.locator('form.pf-build[id^="coach-build-"]').filter({ has: page.locator(`[name=name][value="Club ${name}"]`) }).last();
    assert.equal(await saved.count(), 1);
    assert.equal(await saved.locator('[name=effort_1]').inputValue(), 'm150');
    assert.equal(await saved.locator('[name=reps_2]').inputValue(), '+');
    assert.equal(await saved.locator('[name=pace_2]').inputValue(), '3:20');
    await page.screenshot({ path: `${out}/seance-${name}.png` });
    const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
    assert.equal(wide, false, 'nothing wider than the screen');
    assert.deepEqual(errors, []);
    await ctx.close();
  }
  await browser.close();
  console.log('club session: ok');
})().catch((e) => { console.error(e); process.exit(1); });
