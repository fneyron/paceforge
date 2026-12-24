// Santé under a finger, on synthetic data only (preview_app.py on port 8011, or PF_HEALTH_TOUCH_URL): no chart's tip
// makes the page wider than the screen, a scroll that starts on a chart chooses no day, a tap reads a measured day, the
// same tap or a touch elsewhere lets it go (owner's capture, 2026-12-24).
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_HEALTH_TOUCH_URL || 'http://127.0.0.1:8011';

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    await Promise.all([[393, 1], [320, 1], [393, 2]].map(async ([width, scale]) => {
      const page = await browser.newPage({ viewport: { width, height: 852 }, isMobile: true, hasTouch: true });
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      let loads = 0;
      page.on('domcontentloaded', () => { loads++; });
      await page.goto(base + '/sante', { waitUntil: 'networkidle' });
      await page.evaluate(scale => {
        document.documentElement.style.fontSize = 16 * scale + 'px';
        document.documentElement.classList.toggle('pf-large-text', scale >= 1.4);
      }, scale);
      await page.waitForTimeout(600);
      const cdp = await page.context().newCDPSession(page);
      const touch = (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
      const tap = async (x, y) => { await touch('touchStart', x, y); await touch('touchEnd'); await page.waitForTimeout(140); };
      const key = `${width}px ${scale * 100} %`;
      const fits = async where => assert.deepEqual(await page.evaluate(() => [
        document.documentElement.scrollWidth > document.documentElement.clientWidth,
        [...document.querySelectorAll('.pf-ec > div')].filter(e => e.getBoundingClientRect().right > innerWidth + 1).map(e => e.textContent),
      ]), [false, []], `${key}: ${where} is wider than the screen`);
      const box = async i => {
        await page.evaluate(i => document.querySelectorAll('.pf-ec')[i].scrollIntoView({ block: 'center', behavior: 'instant' }), i);
        return page.locator('.pf-ec').nth(i).boundingBox();
      };
      const readouts = () => page.evaluate(() => [...document.querySelectorAll('.pf-viz-read')].map(e => e.innerText).join('|'));
      const tips = () => page.evaluate(() => [...document.querySelectorAll('.pf-ec > div')].filter(e => e.textContent
        && !e.querySelector('svg') && getComputedStyle(e).visibility !== 'hidden' && +getComputedStyle(e).opacity > 0).length);
      const rest = await readouts();
      await page.evaluate(() => { document.addEventListener('touchstart', () => { window.heard = true; }); });
      await fits('the page');
      for (let i = 0; i < await page.locator('.pf-ec').count(); i++) {
        const at = await box(i);
        if (!at) continue;
        const y = at.y + at.height / 2, x = f => Math.min(at.x + at.width * f, width - 4);
        // a vertical swipe that starts on the chart
        await page.evaluate(() => { window.heard = false; });
        await touch('touchStart', x(0.5), y);
        for (let k = 1; k <= 6; k++) await touch('touchMove', x(0.5) + k, y - 12 * k);
        await touch('touchEnd');
        await page.waitForTimeout(60);
        assert.ok(await page.evaluate(() => window.heard),
          `${key}: chart ${i} keeps its touches from the page (the slide back, back.js)`);
        assert.equal(await readouts(), rest, `${key}: chart ${i}, a scroll chose a day`);
        assert.equal(await tips(), 0, `${key}: chart ${i}, a scroll opened a tip`);
        for (const f of [0.05, 0.35, 0.65, 0.95]) {
          const b = await box(i);
          await tap(x(f), b.y + b.height / 2);
          await fits(`chart ${i} touched at ${f}`);
        }
        await tap(4, 400);   // elsewhere: the page's margin, no link there
        assert.equal(await readouts(), rest, `${key}: chart ${i}, still chosen after a touch elsewhere`);
        await page.waitForTimeout(250);
        assert.equal(await tips(), 0, `${key}: chart ${i}, its tip stays open after a touch elsewhere`);
      }
      // the weigh-ins, weeks apart: any day touched gives a weigh-in, never « — »; the same tap again lets it go
      const weight = page.locator('#tendance-weight .pf-ec');
      if (await weight.count()) {
        await weight.evaluate(e => e.scrollIntoView({ block: 'center', behavior: 'instant' }));
        const b = await weight.boundingBox(), value = () => page.locator('#tendance-weight .pf-viz-read').innerText(), quiet = await value();
        for (const f of [0.1, 0.3, 0.5, 0.7, 0.85]) {
          await tap(b.x + b.width * f, b.y + 60);
          assert.match(await value(), /\d+,\d\s*kg/, `${key}: touched at ${f}: ${await value()}`);
          assert.notEqual(await value(), quiet, `${key}: a tap at ${f} reads nothing`);
          await tap(b.x + b.width * f, b.y + 60);
          assert.equal(await value(), quiet, `${key}: the same tap again must let the day go`);
        }
        // a sideways drag reads the days under the finger
        await touch('touchStart', b.x + 40, b.y + 60);
        for (let k = 1; k <= 8; k++) await touch('touchMove', b.x + 40 + 12 * k, b.y + 60);
        await touch('touchEnd');
        await page.waitForTimeout(100);
        assert.notEqual(await value(), quiet, `${key}: a sideways drag reads nothing`);
      }
      assert.equal(loads, 1, `${key}: a touch left the page`);
      assert.deepEqual(errors, []);
      await page.close();
    }));
    console.log('Santé under a finger: passed at 393 and 320 px, text 100 and 200 %.');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
