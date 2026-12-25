// A session moved by hand and by « Déplacer » (static/js/coaching-calendar.js, docs/coaching.md › « Déplacer »): the
// block under the finger, the trade drawn before the drop, the next week without letting go, « Annuler ».
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/coaching-move.cjs   (PF_MOVE_SCREENSHOTS=<folder> keeps pictures)
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { coachingTab } = require('./app-shell.cjs');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961';
const out = process.env.PF_MOVE_SCREENSHOTS;
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148';

async function open(browser, name, options) {
  const context = await browser.newContext({ ...options, ...(out ? { deviceScaleFactor: 2 } : {}) });
  const page = await context.newPage(), errors = []; page.setDefaultTimeout(8000);
  page.on('pageerror', e => errors.push(e.message));
  if (options.isMobile) {
    await page.addInitScript(() => {
      window.ReactNativeWebView = { postMessage() {} };
      const mark = () => document.documentElement.classList.add('pf-native', 'pf-native-settings', 'pf-native-compact');
      if (document.documentElement) mark();
      else new MutationObserver((_, o) => { if (document.documentElement) { o.disconnect(); mark(); } }).observe(document, { childList: true });
    });
    await page.addInitScript(coachingTab);
  }
  await page.goto(base + '/coaching', { waitUntil: 'networkidle' });
  const view = options.isMobile ? '.pf-cal-week-view' : '.pf-cal-month-view';
  return {
    page, errors, context, view,
    shot: async file => { if (out) await page.screenshot({ path: `${out}/${name}-${file}.png` }); },
    // { day: [the sessions of the plan it holds] } of the view shown
    days: () => page.locator(`${view} .pf-cal-day`).evaluateAll(all => Object.fromEntries(all.map(c => [c.dataset.day || c.value,
      [...c.querySelectorAll('.pf-cal-item[data-open^="s"]')].map(i => i.dataset.open)]))),
    middle: async loc => { const r = await loc.boundingBox(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; },
    answered: async act => { await Promise.all([page.waitForResponse(r => /\/(move|moved-back|calendar)(\?|$)/.test(r.url())), act()]); await page.waitForTimeout(450); },
  };
}

async function finger(context, page) {
  const cdp = await context.newCDPSession(page);
  let at = null;
  const send = (type, p) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: p ? [p] : [] });
  return {
    down: async p => { at = p; await send('touchStart', p); },
    to: async (p, steps = 8) => { const a = at; for (let i = 1; i <= steps; i++) { at = { x: a.x + (p.x - a.x) * i / steps, y: a.y + (p.y - a.y) * i / steps }; await send('touchMove', at); await page.waitForTimeout(16); } },
    up: () => send('touchEnd'),
  };
}

const ANDROID = 'Mozilla/5.0 (Linux; Android 15; Pixel 8 Build/AP4A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/143.0.0.0 Mobile Safari/537.36';

async function phone(browser, name, size, userAgent) {
  const t = await open(browser, name, { viewport: size, isMobile: true, hasTouch: true, userAgent }), { page, view } = t;
  const hand = await finger(t.context, page);
  const before = await t.days(), today = await page.locator('#coach-main').getAttribute('data-today');
  const block = page.locator(`${view} [data-day="${today}"] [data-move]`), id = await block.getAttribute('data-open');
  const other = Object.keys(before).find(d => d > today && before[d].length), theirs = before[other][0];
  const start = await t.middle(block), was = await block.boundingBox();
  // held: the block itself, where it was, whole
  await hand.down(start); await page.waitForTimeout(330);
  const ghost = await page.locator('.pf-cal-ghost').boundingBox();
  assert.ok(Math.abs(ghost.x - was.x) < 2 && Math.abs(ghost.y - was.y) < 2 && Math.abs(ghost.height - was.height) < 2, 'the block stays under the finger');
  // over a day that holds a session: the trade is drawn before the drop
  await hand.to(await t.middle(page.locator(`#coach-w-${other}`))); await page.waitForTimeout(260);
  assert.equal(await page.locator(`#coach-w-${today} .pf-cal-item:visible`).getAttribute('data-open'), theirs, 'theirs comes to the day left');
  assert.equal(await page.locator('.pf-cal-day.is-over .pf-cal-item.is-lifted').count(), 1, 'the place where it lands');
  await t.shot('1-echange');
  // back on its own day: nothing changes
  await hand.to(start); await page.waitForTimeout(200);
  assert.equal(await page.locator('.pf-cal-day.is-over').count(), 0);
  await hand.up(); await page.waitForTimeout(400);
  assert.deepEqual(await t.days(), before);
  assert.equal(await page.locator('.pf-cal-ghost, .pf-cal-dock, .is-lifted, .is-nodrop').count(), 0, 'nothing left behind');
  assert.equal(await page.locator('.pf-coach-addmenu[open], .pf-cal-session.is-open').count(), 0, 'a drag opens nothing');
  // dropped: traded, said, taken back
  await hand.down(start); await page.waitForTimeout(330);
  await hand.to(await t.middle(page.locator(`#coach-w-${other}`))); await t.answered(() => hand.up());
  let now = await t.days();
  assert.deepEqual([now[other], now[today]], [[id], [theirs]], 'the two sessions traded their days');
  await t.shot('2-annuler');
  await t.answered(() => page.locator('#coach-undo-ok').tap());
  assert.deepEqual(await t.days(), before, '« Annuler »: as before');
  assert.equal(await page.locator('#coach-undo').count(), 0);
  // the next week without letting go
  await page.evaluate(() => scrollTo(0, 0));
  await hand.down(await t.middle(block)); await page.waitForTimeout(330);
  const next = page.locator('.pf-cal-dock.is-hand > span').last();
  assert.match(await next.innerText(), /Semaine suivante/);
  await t.answered(async () => { await hand.to(await t.middle(next)); await page.waitForTimeout(500); await t.shot('3-semaine-suivante'); });
  const there = Object.keys(await t.days());
  assert.ok(!there.includes(today), 'the next week is shown');
  assert.equal(await page.locator('.pf-cal-ghost').count(), 1, 'still in hand');
  // let go outside the days: back to the week it came from, nothing moved
  await hand.to({ x: 2, y: 400 }, 3);
  await t.answered(() => hand.up());
  assert.deepEqual(await t.days(), before, 'let go nowhere: nothing moved');
  assert.equal(await page.locator('#coach-moving').count(), 0);
  // … and dropped there
  await page.evaluate(() => scrollTo(0, 0));
  await hand.down(await t.middle(block)); await page.waitForTimeout(330);
  await t.answered(async () => { await hand.to(await t.middle(next)); await page.waitForTimeout(500); });
  await page.waitForTimeout(1300);   // the finger stays on the button: one hold, one week
  assert.deepEqual(Object.keys(await t.days()), there, 'one week only');
  await hand.to(await t.middle(page.locator(`${view} button.is-target:has([data-trade])`).first())); await page.waitForTimeout(260);
  assert.match(await page.locator('.pf-cal-ghost .pf-cal-gives').innerText(), /→ \S+ \d+/, 'the session there says where it goes');
  await t.shot('4b-echange-autre-semaine');
  const cell = page.locator(`${view} button.is-target`).nth(2), goes = await cell.getAttribute('value');
  await hand.to(await t.middle(cell)); await page.waitForTimeout(260);
  await t.shot('4-autre-semaine');
  await t.answered(() => hand.up());
  now = await t.days();
  assert.ok(now[goes].includes(id), 'dropped in the next week');
  await t.answered(() => page.locator('#coach-undo-ok').tap());
  assert.deepEqual(await t.days(), before, '« Annuler » comes back to its week');
  // the finger at the foot of the screen: the page follows, to the last day
  await page.evaluate(() => scrollTo(0, 0));
  await hand.down(await t.middle(block)); await page.waitForTimeout(330);
  await hand.to({ x: 200, y: size.height - 20 }); await page.waitForTimeout(1200);
  const last = await page.locator(`${view} .pf-cal-day`).last().boundingBox();
  assert.ok(last.y + last.height <= size.height + 1, 'Sunday comes in sight');
  await hand.to({ x: 2, y: 400 }, 3); await hand.up(); await page.waitForTimeout(500);
  // « Déplacer »: the same days, one tap
  await page.evaluate(() => scrollTo(0, 0));
  await t.answered(() => block.tap());
  await t.answered(() => page.locator('.pf-cal-session.is-open [id^="coach-move-"]').tap());
  await t.shot('5-deplacer');
  await t.answered(() => page.locator('#coach-moving a:visible', { hasText: 'Semaine suivante' }).tap());
  await t.answered(() => page.locator('#coach-moving a:visible', { hasText: 'Semaine précédente' }).tap());
  await t.answered(() => page.locator(`${view} button[value="${other}"]`).tap());
  assert.deepEqual((await t.days())[other], [id]);
  await t.answered(() => page.locator('#coach-undo-ok').tap());
  assert.deepEqual(await t.days(), before);
  // the server unreachable: the session goes back
  await page.route('**/move', r => r.abort());
  await page.evaluate(() => scrollTo(0, 0));
  await hand.down(await t.middle(block)); await page.waitForTimeout(330);
  await hand.to(await t.middle(page.locator(`#coach-w-${other}`))); await hand.up(); await page.waitForTimeout(500);
  assert.deepEqual(await t.days(), before);
  assert.equal(await page.locator('.pf-cal-ghost, .pf-cal-dock, .is-lifted, .is-away').count(), 0);
  await page.unroute('**/move');
  // the month: a mark a few px wide becomes words above the finger
  await page.click('#coach-vue-mois'); await page.waitForTimeout(200);
  await hand.down(await t.middle(page.locator(`#coach-m-${today} [data-move]`))); await page.waitForTimeout(330);
  await hand.to(await t.middle(page.locator(`#coach-m-${other}`))); await page.waitForTimeout(260);
  assert.match(await page.locator('.pf-cal-ghost').innerText(), /\d/);
  await t.shot('6-mois');
  await hand.to({ x: 2, y: 400 }, 3); await hand.up(); await page.waitForTimeout(500);
  assert.deepEqual(t.errors, []);
  await t.context.close();
}

async function desktop(browser) {
  const t = await open(browser, 'ordinateur', { viewport: { width: 1280, height: 860 } }), { page, view } = t;
  const before = await t.days(), today = await page.locator('#coach-main').getAttribute('data-today');
  const block = page.locator(`${view} [data-day="${today}"] [data-move]`), id = await block.getAttribute('data-open');
  const other = Object.keys(before).find(d => d > today && before[d].length), theirs = before[other][0];
  await block.scrollIntoViewIfNeeded(); await page.evaluate(() => scrollBy(0, 120));
  const from = await t.middle(block), to = await t.middle(page.locator(`#coach-m-${other}`));
  await page.mouse.move(from.x, from.y); await page.mouse.down(); await page.mouse.move(to.x, to.y, { steps: 8 }); await page.waitForTimeout(260);
  assert.equal(await page.locator('.pf-cal-dock.is-hand:visible').count(), 0, 'a mouse has ‹ ›');
  await t.shot('1-echange');
  await t.answered(() => page.mouse.up());
  let now = await t.days();
  assert.deepEqual([now[other], now[today]], [[id], [theirs]]);
  await t.shot('2-annuler');
  await t.answered(() => page.click('#coach-undo-ok'));
  assert.deepEqual(await t.days(), before);
  // › held: the next month, dropped there; Escape: back
  await page.evaluate(() => scrollTo(0, 60));
  const arrow = await t.middle(page.locator('#coach-next-m'));
  const again = await t.middle(block);
  await page.mouse.move(again.x, again.y); await page.mouse.down();
  await t.answered(async () => { await page.mouse.move(arrow.x, arrow.y, { steps: 8 }); });
  assert.notDeepEqual(Object.keys(await t.days()), Object.keys(before), 'the next month');
  await t.answered(() => page.keyboard.press('Escape'));
  await page.mouse.up(); await page.waitForTimeout(300);
  assert.deepEqual(await t.days(), before);
  await t.answered(() => page.locator('#jour [id^="coach-move-"]').first().click());
  await t.shot('3-deplacer');
  await t.answered(() => page.click('#coach-move-cancel'));
  assert.deepEqual(t.errors, []);
  await t.context.close();
}

(async () => {
  const browser = await chromium.launch();
  try { await phone(browser, 'iphone', { width: 393, height: 760 }, IPHONE); console.log('iphone ok');
    await phone(browser, 'android', { width: 412, height: 780 }, ANDROID); console.log('android ok'); await desktop(browser); console.log('desktop ok'); } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
