// Coaching (beta, every account): the calendar (owner, 2–4 Dec 2026; docs/coaching.md › « Les écrans ») in a
// browser — the month by default on a wide screen, the week on a phone (owner, 18 and 21 Dec 2026), the other by choice, « Semaine | Mois » remembered on the device; every state
// of a day in words; the keyboard in the grid; the day's « Prévu » with its targets, « Fait » with its laps,
// « Ressenti » with five words; the address a notification opens (?jour=…#ressenti); a day off; « Déplacer » by the
// keyboard and a session dragged with a mouse; the options as a list; the follower's page; without JavaScript;
// 200 % text; 320, 393 and 1280 px, light and dark — then the onboarding. Local synthetic preview only.
// Start three fixtures (tests/browser/coaching_preview.py), each its own temporary database:
//   PF_COACHING_AS=athlete uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8861
//   PF_COACHING_AS=coach   uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8862
//   PF_COACHING_AS=new     uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8863
// Run with Playwright installed: node tests/browser/coaching-visuals.cjs
// Screenshots (deviceScaleFactor 2) go to PF_COACHING_SCREENSHOTS; PF_COACHING_BEFORE: a screenshot of the page
// before (7388c07) for before-after-1280.png.
// Screenshots (deviceScaleFactor 2) go to PF_COACHING_SCREENSHOTS.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const athlete = process.env.PF_COACHING_ATHLETE || 'http://127.0.0.1:8861';
const coach = process.env.PF_COACHING_COACH || 'http://127.0.0.1:8862';
const fresh = process.env.PF_COACHING_NEW || 'http://127.0.0.1:8863';
const out = process.env.PF_COACHING_SCREENSHOTS || '/tmp/paceforge-coaching';

async function synthetic(url, as) {
  const fixture = await (await fetch(url + '/__preview/coaching')).json();
  assert.equal(fixture.synthetic, true, 'Never run against a real account');
  assert.equal(fixture.as, as);
  return fixture;
}

// What the phone app injects into every page (mobile/src/navigation.ts, appShellScript), read from the source and
// bound to the fixture's origin instead of paceforge.fr. `old`: the same script without the two statements that
// announce the native Coaching tab, as the versions installed before it run it.
const SHELL = (() => {
  const source = fs.readFileSync(path.resolve(__dirname, '../../mobile/src/navigation.ts'), 'utf8');
  const script = /export const appShellScript = `([^`]+)`;/.exec(source)[1];
  const marker = /^\s*window\.paceforgeNativeCoaching = 1;\n\s*document\.documentElement\.classList\.add\('pf-native-coaching'\);\n/m;
  assert.ok(marker.test(script), 'the shell announces its Coaching tab');
  // « Mon agenda »'s Google Agenda and Outlook in the system's sign-in sheet: announced by the shells since (`noagenda`:
  // one with the Coaching tab but from before that; `old` predates both)
  const agenda = /^\s*window\.paceforgeNativeAgenda = 1;\n\s*document\.documentElement\.classList\.add\('pf-native-agenda'\);\n/m;
  assert.ok(agenda.test(script), 'the shell announces its agenda sign-in sheet');
  // the iPhone's calendar read on the phone (« Mon agenda »): announced by the iPhone app since (`nocal`: an app with
  // everything above but from before that)
  const phone = /export const phoneCalendarShellScript = `([^`]+)`;/.exec(
    fs.readFileSync(path.resolve(__dirname, '../../mobile/src/phone-calendar.ts'), 'utf8'))[1];
  assert.ok(/window\.paceforgeNativeCalendar = 1;/.test(phone), 'the iPhone app announces its calendar reading');
  const bind = (text, origin) => text.split('${JSON.stringify(ORIGIN)}').join(JSON.stringify(origin));
  return { new: origin => bind(script + phone, origin), nocal: origin => bind(script, origin),
    old: origin => bind(script.replace(marker, '').replace(agenda, ''), origin),
    noagenda: origin => bind(script.replace(agenda, ''), origin) };
})();

// A page as a phone or a desktop sees it. `app`: inside the phone app's WebView — 'new', the app with the native
// Coaching tab; 'old', an installed version from before it. Its shell hides the web header and tab bar and says what
// it can do on <html>; base.html adds .pf-native when ReactNativeWebView exists.
async function open(browser, { width, dark = false, app = false, height = 852 }) {
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 2, isMobile: width < 700,
    hasTouch: width < 700, colorScheme: dark ? 'dark' : 'light', reducedMotion: 'reduce' });
  page.errors = [];
  page.on('pageerror', error => page.errors.push(error.message));
  if (app) await page.addInitScript(([shell, origins]) => {
    window.appMessages = [];
    window.ReactNativeWebView = { postMessage(text) { try { window.appMessages.push(JSON.parse(text)); } catch (_) {} } };
    // as the WebView does: once at the document's start (its root element exists), once when it has loaded
    const run = () => { if (shell[location.origin]) new Function(shell[location.origin])(); };
    if (document.documentElement) run();
    else new MutationObserver((_, o) => { if (document.documentElement) { o.disconnect(); run(); } }).observe(document, { childList: true });
    addEventListener('load', run);
  }, [Object.fromEntries([athlete, coach, fresh].map(url => [new URL(url).origin, SHELL[app](new URL(url).origin)]))]);
  return page;
}

// The three ways a page is seen at phone width, and what each one shows of the ways in and out.
const SHELLS = [false, 'new', 'old'];
const suffix = app => (app ? `-app${app === 'old' ? '-old' : app === 'nocal' ? '-before-iphone' : ''}` : '');

// One htmx tap: the request it sends has answered and the calendar part is swapped.
async function swap(page, action) {
  const answered = page.waitForResponse(r => r.request().headers()['hx-request'] === 'true' && r.url().includes('/coaching'));
  await action();
  assert.ok((await answered).ok(), 'the partial answered');
  await page.waitForFunction(() => !document.querySelector('.htmx-request, .htmx-swapping, .htmx-settling'));
}

// The onboarding's week, drawn again after a chip changed: its request has answered and the parts are swapped.
async function redrawn(page, action) {
  const answered = page.waitForResponse(r => r.url().includes('/coaching/apercu'));
  await action();
  const response = await answered;
  assert.equal(response.status(), 200, 'the preview answers 200');
  assert.equal(response.request().method(), 'GET', 'the preview only reads');
  await page.waitForFunction(() => !document.querySelector('.htmx-request, .htmx-swapping, .htmx-settling'));
}

// The bars of the onboarding's week: [column, kind, duration] in reading order.
const previewBars = page => page.locator('#coach-preview .pf-coach-pv-col').evaluateAll(cols => cols.flatMap((col, i) =>
  [...col.querySelectorAll('.pf-coach-bar-s')].map(bar => [i, bar.className.replace(/.*is-/, ''), bar.previousElementSibling.textContent])));

// What is seen of a kind of control in the swapped part (a closed fold's content does not count).
const seen = (page, selector) => page.locator(selector).evaluateAll(all => all.filter(el => {
  if (!el.getClientRects().length) return false;
  for (let fold = el.closest('details:not([open])'); fold; fold = fold.parentElement && fold.parentElement.closest('details:not([open])')) {
    if (!(el.matches('summary') && el.parentElement === fold)) return false;
  }
  return true;
}).map(el => el.innerText.replace(/\s+/g, ' ').trim()));

// What a sighted reader sees of an element: its text without what is said to a screen reader only (.sr-only).
const sighted = loc => loc.evaluate(el => { const c = el.cloneNode(true); c.querySelectorAll('.sr-only').forEach(x => x.remove()); return c.textContent.replace(/\s+/g, ' ').trim(); });
const sightedAll = loc => loc.evaluateAll(all => all.map(el => { const c = el.cloneNode(true); c.querySelectorAll('.sr-only').forEach(x => x.remove()); return c.textContent.replace(/\s+/g, ' ').trim(); }));

async function noOverflow(page, label) {
  const sizes = await page.evaluate(() => ({ viewport: innerWidth, page: document.documentElement.scrollWidth }));
  assert.ok(sizes.page <= sizes.viewport + 1, label + ': horizontal overflow ' + JSON.stringify(sizes));
  const clipped = await page.evaluate(() => [...document.querySelectorAll('.pf-coach-card, .pf-coach-entry, .pf-cal-plan, .pf-cal-detail, .pf-cal-session, .pf-coach-sheet')].flatMap(card => {
    const box = card.getBoundingClientRect();
    return [...card.querySelectorAll('h2, h3, p, a, button, select, input, textarea, label, summary, svg.pf-effort, figure, .pf-coach-pv, table')].flatMap(el => {
      if (!el.getClientRects().length || el.closest('.sr-only')) return [];
      const r = el.getBoundingClientRect();
      return r.left < box.left - 1 || r.right > box.right + 1 ? [(el.id || el.className || el.tagName) + ' ' + Math.round(r.right - box.right)] : [];
    });
  }));
  assert.deepEqual(clipped, [], label + ': content outside its card');
}

// Every visible control of the swapped part is at least 40 px tall (the house's 44 px targets, 40 for the round steps).
// The plan's bars are a strip of weeks (each week is also reached by ‹ › in the calendar): left out, and the laps
// chart's own controls (the activity page's).
async function targets(page, label) {
  const small = await page.evaluate(() => [...document.querySelectorAll('#coach-main a, #coach-main button, #coach-main select, #coach-main summary, #coach-options a, #coach-options button')].flatMap(el => {
    if (!el.getClientRects().length || el.matches('.pf-cal-bar') || el.closest('.pf-viz')) return [];
    // the fields of a closed fold are not shown (the browser keeps their boxes: content-visibility)
    const fold = el.closest('details:not([open])');
    if (fold && !(el.matches('summary') && el.parentElement === fold)) return [];
    const r = el.getBoundingClientRect();
    return r.height < 40 || r.width < 36 ? [(el.id || el.className) + ' ' + Math.round(r.width) + '×' + Math.round(r.height)] : [];
  }));
  assert.deepEqual(small, [], label + ': touch targets under 40 px');
}

async function shot(page, name) {
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  const size = page.viewportSize();
  await page.setViewportSize({ width: size.width, height: Math.max(size.height, height) });
  await page.evaluate(() => scrollTo({ top: 0, behavior: 'instant' }));
  await page.screenshot({ path: `${out}/${name}.png` });
  await page.setViewportSize(size);
}

async function theme(page, dark) {
  await page.evaluate(d => document.documentElement.classList.toggle('dark', d), dark);
}

// A finger, as the phone sends it (Chromium's own touch events, through the compositor: a stroke really scrolls the
// page, a hold really waits). `stroke`: a quick move, the page's scroll or a swipe; `hold`: still for 350 ms (the
// calendar lifts a session after 250), then moved — the finger stays down when `end` is false.
async function fingerOf(page) {
  const cdp = await page.context().newCDPSession(page);
  const send = (type, points) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: points });
  const path = async (from, to, steps) => {
    for (let i = 1; i <= steps; i++) {
      await send('touchMove', [{ x: from.x + (to.x - from.x) * i / steps, y: from.y + (to.y - from.y) * i / steps }]);
      await page.waitForTimeout(16);
    }
  };
  return {
    stroke: async (from, to) => { await send('touchStart', [from]); await path(from, to, 6); await send('touchEnd', []); },
    hold: async (from, to, end = true) => {
      await send('touchStart', [from]); await page.waitForTimeout(350); await path(from, to, 12);
      if (end) await send('touchEnd', []);
    },
    move: (from, to) => path(from, to, 8),
    up: () => send('touchEnd', []),
  };
}

async function centre(page, selector) {
  const b = await page.locator(selector).boundingBox();
  return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
}

// What the calendar shows while a session is held: the classes of the days, the ghost's box, the page's width.
async function held(page) {
  return page.evaluate(() => {
    const ghost = document.querySelector('.pf-coach-ghost');
    const days = [...document.querySelectorAll('#coach-main .pf-coach-day')];
    return { dragging: document.querySelector('#coach-main.is-dragging') !== null, ghost: ghost && ghost.getBoundingClientRect().toJSON(),
      label: ghost && ghost.title, drops: days.filter(d => d.classList.contains('is-drop')).map(d => d.id),
      warn: days.filter(d => d.classList.contains('is-drop-warn')).map(d => d.id),
      over: days.filter(d => d.classList.contains('is-over')).map(d => d.id),
      faded: days.filter(d => !d.matches('.is-drop, .is-home')).map(d => getComputedStyle(d).opacity),
      lifted: ghost && [getComputedStyle(ghost).transform, getComputedStyle(ghost).boxShadow],
      wide: document.documentElement.scrollWidth > innerWidth + 1 };
  });
}

// The contrast of a ticket's text on its ground (WCAG), read from the computed colours.
async function ticketContrast(page) {
  return page.locator('.pf-coach-ticket').evaluateAll(all => all.map(t => {
    const rgb = c => c.match(/[\d.]+/g).slice(0, 3).map(Number);
    const lum = ([r, g, b]) => [r, g, b].map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; })
      .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
    const title = t.querySelector('.pf-coach-s-title');
    const [a, b] = [lum(rgb(getComputedStyle(title).color)), lum(rgb(getComputedStyle(t).backgroundColor))];
    return { kind: t.closest('.pf-coach-session').className.replace('pf-coach-session ', ''), ratio: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) };
  }));
}

// The sheet as it stands: open (the modal dialog), the tool shown, the page behind locked.
async function sheet(page) {
  return page.evaluate(() => {
    const d = document.querySelector('dialog.pf-coach-dialog'), open = [...document.querySelectorAll('.pf-coach-panel.is-open')].map(p => p.id);
    return { open: !!(d && d.open), tool: open[0] || null, locked: getComputedStyle(document.documentElement).overflow === 'hidden',
      focusInside: !!(d && d.contains(document.activeElement)), focus: document.activeElement && document.activeElement.id,
      box: d && d.getBoundingClientRect().toJSON() };
  });
}

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const fixture = await synthetic(athlete, 'athlete');
  await synthetic(coach, 'coach');
  await synthetic(fresh, 'new');
  const browser = await chromium.launch({ headless: true });
  try {
    const today = fixture.day;
    const at = k => { const d = new Date(today + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + k); return d.toISOString().slice(0, 10); };
    const monday = at(-3), tuesday = at(-2), wednesday = at(-1);  // the preview's today is a Thursday

    // ── the month (wide) and the week (phones): every state of a day, in words ──
    {
      const page = await open(browser, { width: 1280, height: 900 });
      await page.goto(athlete + '/coaching', { waitUntil: 'networkidle' });
      assert.equal(await page.locator('.pf-cal-month-view').isVisible(), true, 'a wide screen: the month');
      assert.equal(await page.locator('.pf-cal-week-view').isVisible(), false);
      assert.equal(await page.locator('#coach-vue-mois').getAttribute('aria-current'), 'true');
      const cells = await page.locator('.pf-cal-month-view a.pf-cal-day').evaluateAll(all => all.map(a => [a.dataset.day, a.getAttribute('aria-label'), a.className]));
      const by = day => cells.find(c => c[0] === day);
      assert.match(by(monday)[1], /faite, \d+ minutes/, 'done');
      assert.match(by(tuesday)[1], /pas faite/, 'missed');
      assert.match(by(wednesday)[1], /sortie hors plan/, 'outside the plan');
      assert.match(by(today)[1], /\(aujourd’hui\)/);
      assert.ok(cells.some(c => /indisponible/.test(c[1]) && /is-off/.test(c[2])), 'unavailable');
      assert.ok(cells.some(c => /déplacée au/.test(c[1])), 'moved, and where to');
      assert.ok(cells.some(c => /prévue, \d+/.test(c[1])), 'planned');
      // the strip: its legend right under it, the phases' names only (owner, 6 Dec 2026: « alléger »); the current
      // week labelled; the phases' dates and the volume's sentence are in « Comment ça marche »
      const plan = await sighted(page.locator('.pf-cal-plan'));
      assert.match(plan, /cette semaine/);
      assert.equal(await page.locator('.pf-cal-barlabel, .pf-cal-figures').count(), 0, 'no figure over or under the bars');
      const strip = await page.locator('.pf-cal-strip').boundingBox(), now = await page.locator('.pf-cal-nowline span').boundingBox();
      assert.ok(now.x >= strip.x - 1 && now.x + now.width <= strip.x + strip.width + 1, '« cette semaine » inside the strip');
      assert.match(plan, /Base\s*Spécifique\s*Affûtage\s*Course$/);
      // the bubbles over the bars (shown on hover only) name their week; nothing else under the bars does
      const bare = await page.locator('.pf-cal-plan').evaluate(el => { const c = el.cloneNode(true); c.querySelectorAll('.pf-cal-tip').forEach(t => t.remove()); return c.textContent; });
      assert.doesNotMatch(bare, /par semaine|nov\.|janv\./);
      const how = (await page.locator('#coach-tool-how').textContent()).replace(/\s+/g, ' ');
      assert.match(how, /Ton plan\s: Base du \d+\s\S+ au \d+\s\S+, Spécifique du .* la course le \d+/);
      assert.match(how, /De \dh\d\d à \dh\d\d par semaine/);
      // a week run: its planned bar pale, the time run (b) in the phase's colour
      const fills = await page.locator('.pf-cal-bar:not(.is-ran) i, .pf-cal-bar b').evaluateAll(all => [...new Set(all.map(i => getComputedStyle(i).backgroundColor))]);
      const swatches = await page.locator('.pf-cal-legend i').evaluateAll(all => all.map(i => getComputedStyle(i).backgroundColor));
      assert.deepEqual(fills.filter(f => !swatches.includes(f)), [], 'every bar colour is in the legend');
      // the day beside the month
      const grid = await page.locator('.pf-cal').boundingBox(), detail = await page.locator('#jour').boundingBox();
      assert.ok(detail.x > grid.x + grid.width - 2, 'the day beside the month');
      await noOverflow(page, 'calendar 1280');
      await shot(page, 'calendar-1280');
      // the keyboard in the grid: one day in the tab order, the arrows move, Enter opens it
      await page.locator(`#coach-m-${today}`).focus();
      await page.keyboard.press('ArrowLeft');
      assert.equal(await page.evaluate(() => document.activeElement.id), `coach-m-${wednesday}`);
      await page.keyboard.press('ArrowDown');
      assert.equal(await page.evaluate(() => document.activeElement.id), `coach-m-${at(6)}`, 'a row down: a week later');
      await page.keyboard.press('ArrowUp');
      await swap(page, () => page.keyboard.press('Enter'));
      assert.match(await page.locator('#coach-day-h').innerText(), /^Hier · mercredi/);
      assert.match((await page.locator('#jour').innerText()).replace(/\s+/g, ' '), /Sortie hors plan .*FAIT .*Distance/i);
      // « Semaine »: remembered on this device, applied at once and on the next visit
      await page.locator('#coach-vue-semaine').click();
      assert.equal(await page.locator('.pf-cal-week-view').isVisible(), true);
      assert.equal(await page.evaluate(() => localStorage.getItem('pf-coach-vue-3')), 'semaine');
      await page.goto(athlete + '/coaching', { waitUntil: 'networkidle' });
      assert.equal(await page.locator('.pf-cal-week-view').isVisible(), true, 'the choice is kept');
      assert.equal(await page.locator('#coach-vue-semaine').getAttribute('aria-current'), 'true');
      await swap(page, () => page.locator('#coach-next-w').click());
      const card = await sighted(page.locator(`#coach-w-${at(7)}`));
      assert.match(card, /seuil|Fartlek|Côtes|Intervalles/, 'the week on a wide screen: the full card');
      assert.match(card, /Échauffement · 15 min/, 'its targets visible without opening it');
      await noOverflow(page, 'week 1280');
      await shot(page, 'week-1280');
      await page.evaluate(() => localStorage.removeItem('pf-coach-vue-3'));
      // the detail of a done session: « Prévu », « Fait » and its laps, « Ressenti »
      await page.goto(`${athlete}/coaching?jour=${monday}&vue=mois`, { waitUntil: 'networkidle' });
      await shot(page, 'detail-done-1280');
      assert.deepEqual(page.errors, [], 'calendar 1280: browser errors');
      await page.close();
    }
    for (const width of [393, 320]) for (const dark of [false, true]) {
      const key = `${width}${dark ? '-dark' : ''}`;
      const page = await open(browser, { width, dark });
      await page.goto(athlete + '/coaching', { waitUntil: 'networkidle' });
      await theme(page, dark);
      // the week by default on a phone (owner, 21 Dec 2026: « Pour le coaching prévu réalisé peut être la vue semaine
      // est mieux sur téléphone ? »), the month on a wide screen
      assert.equal(await page.locator('.pf-cal-week-view').isVisible(), true, key + ': a phone: the week by default');
      assert.equal(await page.locator('.pf-cal-month-view').isVisible(), false, key + ': not the month');
      await noOverflow(page, key + ' week by default');
      if (width === 393 && !dark) await shot(page, 'week-default-393');
      await page.goto(athlete + '/coaching?vue=semaine', { waitUntil: 'networkidle' });
      await theme(page, dark);
      assert.equal(await page.locator('.pf-cal-week-view').isVisible(), true, key + ': a phone: the week chosen');
      assert.equal(await page.locator('.pf-cal-week-view a.pf-cal-day').count(), 7);
      const rows = await page.locator('.pf-cal-week-view a.pf-cal-day').evaluateAll(all => all.map(a => a.getBoundingClientRect().width));
      assert.ok(rows.every(w => w > width - 60), key + ': seven full-width rows');
      // a session not done: no word, the cell struck through (owner, 10 Dec 2026); a screen reader still hears it
      const missed = page.locator(`#coach-w-${tuesday} .pf-cal-item.is-missed`);
      assert.doesNotMatch(await sighted(page.locator(`#coach-w-${tuesday}`)), /pas faite/, key + ': no word for a missed session');
      assert.match(await missed.locator('.pf-cal-word').evaluate(el => getComputedStyle(el).textDecorationLine), /line-through/, key + ': struck through');
      assert.equal(await missed.locator('.pf-cal-graph').count() ? await missed.locator('.pf-cal-graph').isVisible() : false, false, key + ': no graph');
      assert.match(await page.locator(`#coach-w-${tuesday}`).getAttribute('aria-label'), /pas faite/, key + ': said to a screen reader');
      assert.match(await sighted(page.locator(`#coach-w-${monday}`)), /\d+′/);
      // no key under the calendar (owner, 8 Dec 2026)
      assert.equal(await page.locator('.pf-cal-key').count(), 0);
      // « Semaine | Mois » and ‹ › on one row, the title under it on one line, the week's line in words
      const sw = await page.locator('.pf-cal-switch').boundingBox(), nx = await page.locator('#coach-next-w').boundingBox();
      assert.ok(Math.abs((sw.y + sw.height / 2) - (nx.y + nx.height / 2)) < 4, key + ': the switch and the arrows on one row');
      const title = await page.locator('#coach-week-h').boundingBox();
      assert.ok(title.y >= sw.y + sw.height - 1 && title.height < 34, key + ': the title under them, on one line');
      assert.match(await sighted(page.locator('#coach-week-h')), /^\d+\s\S+ – \d+\s\S+$/);
      assert.match(await sighted(page.locator('#coach-weekline .pf-cal-weeksum')), /^Spécifique · (\dh\d\d|\d+ min) faites · \dh\d\d prévues$/);
      if (width === 393) {
        // the first day of the week visible without scrolling, under the header, above the tab bar
        const first = await page.locator('.pf-cal-week-view a.pf-cal-day').first().boundingBox();
        const bar = await page.locator('.pf-tabbar').boundingBox();
        assert.ok(first.y + 60 < (bar ? bar.y : 852), key + ': the first day seen at once ' + first.y);
      }
      await noOverflow(page, key);
      await targets(page, key);
      await shot(page, `week-${key}`);
      if (width === 393 && !dark) {
        await shot(page, 'calendar-393');
        await page.locator('#coach-vue-mois').click();
        assert.equal(await page.locator('.pf-cal-month-view').isVisible(), true);
        const box = await page.locator(`#coach-m-${today}`).boundingBox();
        assert.ok(box.width >= 44 && box.width <= 60, key + ': a month cell about 50 px ' + box.width);
        await noOverflow(page, key + ' month');
        await shot(page, 'month-393');
        await page.evaluate(() => localStorage.removeItem('pf-coach-vue-3'));
      }
      if (width === 320 && !dark) await shot(page, 'calendar-320');
      if (width === 393 && dark) await shot(page, 'calendar-393-dark');
      assert.deepEqual(page.errors, [], key + ': browser errors');
      await page.close();
    }

    // ── the day: « Prévu » with its targets, « Fait » with its laps, « Ressenti » with five words ──
    {
      const page = await open(browser, { width: 393 });
      // a quality session to come: one line per block, each number labelled
      let found = null;
      for (let k = 1; k <= 14 && !found; k++) {
        await page.goto(`${athlete}/coaching?jour=${at(k)}`, { waitUntil: 'networkidle' });
        if (await page.locator('#jour tr.is-effort').count()) found = at(k);
      }
      assert.ok(found, 'a quality session within two weeks');
      const table = await page.locator('#jour .pf-cal-plan-t').innerText();
      assert.match(table, /Échauffement\s+15 min/);
      assert.match(table, /\d+ × \d+\s*min/);
      assert.match(table, /\/km|à l’effort/);
      assert.match(table, /bpm/);
      assert.match(table, /Retour au calme/);
      assert.match(await page.locator('#jour .pf-cal-total').innerText(), /Total\s+\d/);
      const noBar = () => page.addStyleTag({ content: '.pf-tabbar, .pf-top { visibility: hidden !important; }' });
      await noBar();
      await page.locator('#jour').screenshot({ path: `${out}/detail-planned-393.png` });
      // the address a notification opens: the day, its rating in view
      await page.goto(`${athlete}/coaching?jour=${monday}#ressenti`, { waitUntil: 'networkidle' });
      const rate = page.locator('#ressenti');
      assert.equal(await rate.isVisible(), true);
      const r = await rate.boundingBox();
      assert.ok(r.y >= 0 && r.y < 852, 'scrolled to the rating ' + r.y);
      assert.deepEqual(await page.locator('#ressenti [data-feel] span').allInnerTexts(), ['Très facile', 'Facile', 'Bien', 'Dur', 'Très dur']);
      assert.doesNotMatch(await rate.innerText(), /Ton ressenti ajuste/);
      assert.equal(await page.locator('#jour figure[data-viz-key="intervalles"]').count(), 1, 'the laps drawn');
      assert.match(await page.locator('#jour .pf-viz-laps .pf-viz-read-txt').innerText(), /^6 tours/, 'kilometre laps are « tours »');
      const refs = await page.locator('#jour .pf-viz-laps svg text').evaluateAll(all => all.map(t => t.getBoundingClientRect().left));
      const bars = await page.locator('#jour .pf-viz-laps rect.pf-lap').evaluateAll(all => Math.max(...all.map(r => r.getBoundingClientRect().right)));
      assert.ok(refs.every(x => x >= bars - 1), 'the reference labels beside the bars, never under them');
      const words = (await page.locator('#jour').innerText()).replace(/\s+/g, ' ');
      assert.match(words, /PRÉVU .*FAIT .*Distance .*Allure moyenne .*RESSENTI/i);
      assert.doesNotMatch(words, /Fait autrement|⋯/);
      await noBar();
      await page.locator('#jour').screenshot({ path: `${out}/detail-done-393.png` });
      // the rating, by touch: saved, shown chosen
      await swap(page, () => page.locator('#ressenti [data-feel]').nth(2).click());
      assert.equal(await page.locator('#ressenti [data-feel][aria-pressed="true"] span').innerText(), 'Bien');
      assert.deepEqual(page.errors, [], 'detail: browser errors');
      await page.close();
    }

    // ── a day off moves its session; « Déplacer » by the keyboard; a session dragged with a mouse ──
    {
      const page = await open(browser, { width: 393 });
      const offDay = at(9);  // next Saturday? whatever the day: the toggle is on every day to come
      await page.goto(`${athlete}/coaching?jour=${offDay}`, { waitUntil: 'networkidle' });
      await swap(page, () => page.locator(`#coach-off-${offDay}`).click());
      assert.match(await page.locator('#jour .pf-cal-offline').innerText(), /^Indispo$/);
      assert.match(await page.locator(`#coach-off-${offDay}`).innerText(), /Finalement, je suis disponible/);
      await swap(page, () => page.locator(`#coach-off-${offDay}`).click());
      assert.match(await page.locator(`#coach-off-${offDay}`).innerText(), /Je ne suis pas disponible ce jour/);
      // « Déplacer », then a day, by the keyboard
      let day = null;
      for (let k = 1; k <= 6 && !day; k++) {
        await page.goto(`${athlete}/coaching?jour=${at(k)}`, { waitUntil: 'networkidle' });
        if (await page.locator('#jour [id^="coach-move-"]').count()) day = at(k);
      }
      assert.ok(day, 'a session to move');
      await page.locator('#jour [id^="coach-move-"]').first().focus();
      await swap(page, () => page.keyboard.press('Enter'));
      assert.match(await page.locator('#coach-moving').innerText(), /Où placer .* Choisis un jour/);
      // a phone opens on the week (owner, 21 Dec 2026): its days take the session
      const targetsFree = await page.locator('.pf-cal-week-view button.pf-cal-day:not([disabled])').evaluateAll(all => all.map(b => b.value));
      assert.ok(targetsFree.length >= 1, 'days that take it');
      await page.locator(`.pf-cal-week-view button.pf-cal-day[value="${targetsFree[0]}"]`).focus();
      await swap(page, () => page.keyboard.press('Enter'));
      assert.match(await page.locator('#coach-day-h').innerText(), new RegExp(String(Number(targetsFree[0].slice(8)))));
      // « Déplacer » tapped in the session open over the page: it closes, the days are there to be tapped (owner,
      // 23 Dec 2026: « Quand je clique sur déplacer ça plante »)
      await swap(page, () => page.locator('.pf-cal-week-view a.pf-cal-day.is-selected [data-open]').first().click());
      await swap(page, () => page.locator('.pf-cal-session.is-open [id^="coach-move-"]').click());
      assert.equal(await page.locator('.pf-cal-session.is-open').count(), 0, 'the session no longer covers the calendar');
      const free = page.locator('.pf-cal-week-view button.pf-cal-day:not([disabled])').first();
      const goes = await free.getAttribute('value');
      await swap(page, () => free.click());
      assert.match(await page.locator('#coach-day-h').innerText(), new RegExp(String(Number(goes.slice(8)))));
      assert.deepEqual(page.errors, [], 'moving: browser errors');
      await page.close();
      const wide = await open(browser, { width: 1280, height: 900 });
      await wide.goto(athlete + '/coaching', { waitUntil: 'networkidle' });
      const block = wide.locator('.pf-cal-month-view .pf-cal-item[data-move]').first();
      const to = (await block.getAttribute('data-to')).split(' ')[0];
      const from = await block.boundingBox(), dest = await wide.locator(`#coach-m-${to}`).boundingBox();
      await wide.mouse.move(from.x + 10, from.y + 10);
      await wide.mouse.down();
      await wide.mouse.move(from.x + 30, from.y + 20, { steps: 4 });
      assert.ok(await wide.locator('.pf-cal-ghost').count() === 1, 'the session held floats');
      assert.ok(await wide.locator('.pf-cal-day.is-drop').count() >= 1);
      await wide.mouse.move(dest.x + dest.width / 2, dest.y + dest.height / 2, { steps: 8 });
      await swap(wide, () => wide.mouse.up());
      assert.equal(await wide.locator('.pf-cal-ghost').count(), 0);
      assert.deepEqual(wide.errors, [], 'drag: browser errors');
      await wide.close();
    }

    // ── the options: a list, each line its title and what it does ──
    {
      const page = await open(browser, { width: 393 });
      await page.goto(athlete + '/coaching', { waitUntil: 'networkidle' });
      await page.locator('#coach-options-btn').click();
      await page.waitForTimeout(400);
      const lines = await page.locator('.pf-coach-optlist .pf-coach-opt').evaluateAll(all => all.map(a => [a.querySelector('b').textContent, a.querySelector('small').textContent]));
      assert.deepEqual(lines.map(l => l[0]), ['Mes jours de course', 'Éviter mes rendez-vous', 'Envoyer mes séances dans mon calendrier', 'Partager mon plan', 'Suivre un plan', 'Comment ça marche']);
      assert.ok(lines.every(l => l[1].length > 5), 'each line says what it does');
      assert.match(await page.locator('#coach-form-switch').innerText(), /Adapter à ma forme\s+Allège la séance du jour/);
      await page.screenshot({ path: `${out}/options-393.png` });
      assert.deepEqual(page.errors, [], 'options: browser errors');
      await page.close();
    }

    // ── the follower: the same calendar, read-only, nothing private ──
    {
      const page = await open(browser, { width: 393 });
      await page.goto(`${coach}/coaching/athletes/${fixture.ids.athlete}?jour=${monday}`, { waitUntil: 'networkidle' });
      const main = await page.locator('#coach-main').innerText();
      assert.match(main, /Fait/);
      for (const word of [/bpm/, /Cardio/, /Indispo/, /Ton ressenti/, /récupération basse/i, /agenda/i, /Je ne suis pas disponible/, /comptée comme/]) {
        assert.doesNotMatch(main, word, 'the follower never reads ' + word);
      }
      assert.equal(await page.locator('#coach-main [data-feel]').count(), 0, 'no rating buttons');
      // one way between the plans: « Mon plan », each plan followed — no list to go through, no way back to it
      assert.equal(await page.locator('h1').innerText(), 'Coaching', 'follower: the same title');
      assert.equal(await page.locator('.pf-back:visible').count(), 0, 'follower: no way back to a list');
      const plans = page.locator('.pf-coach-plans a');
      assert.deepEqual((await plans.allInnerTexts()).map(t => t.trim()), ['Mon plan', 'Stella'], 'follower: the row of plans');
      assert.equal(await page.locator('.pf-coach-plans a[aria-current]').innerText(), 'Stella', 'follower: whose plan');
      for (const box of await plans.evaluateAll(all => all.map(a => a.getBoundingClientRect().height))) assert.ok(box >= 40, 'follower: a row one can tap');
      assert.doesNotMatch(await page.locator('.pf-coach').innerText(), /ne partage pas/, 'follower: nothing said about what is not shared');
      await noOverflow(page, 'follower');
      await shot(page, 'follower-393');
      await page.goto(new URL('/coaching/athletes', page.url()).href);
      await page.waitForURL(/\/coaching\/athletes$/);
      assert.equal(await page.locator('h1').innerText(), 'Suivre un plan', 'follower: the code');
      assert.equal(await page.locator('.pf-coach-main article').count(), 0, 'follower: no list of plans there');
      assert.ok((await page.locator('#coach-code').boundingBox()).height >= 44, 'follower: the code field');
      await noOverflow(page, 'follower add');
      await shot(page, 'follower-add-393');
      assert.deepEqual(page.errors, [], 'follower: browser errors');
      await page.close();
    }

    // ── without JavaScript: the views and the days are links, the forms post ──
    {
      const ctx = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 393, height: 852 } });
      const page = await ctx.newPage();
      await page.goto(athlete + '/coaching', { waitUntil: 'load' });
      assert.equal(await page.locator('.pf-cal-week-view').isVisible(), true, 'a phone: the week by default');
      await page.locator('#coach-vue-mois').click();
      await page.waitForLoadState('load');
      assert.match(page.url(), /vue=mois/);
      assert.equal(await page.locator('.pf-cal-month-view').isVisible(), true);
      await page.locator('#coach-vue-semaine').click();
      await page.waitForLoadState('load');
      assert.match(page.url(), /vue=semaine/);
      assert.equal(await page.locator('.pf-cal-week-view').isVisible(), true);
      await page.locator('#coach-vue-mois').click();
      await page.waitForLoadState('load');
      assert.match(page.url(), /vue=mois/);
      assert.equal(await page.locator('.pf-cal-month-view').isVisible(), true);
      await page.locator(`#coach-m-${monday}`).click();
      await page.waitForLoadState('load');
      assert.match(page.url(), new RegExp(`jour=${monday}`));
      assert.match(await page.locator('#jour').innerText(), /Fait/);
      await ctx.close();
    }

    // ── 200 % text: nothing leaves its box ──
    {
      const page = await open(browser, { width: 393 });
      await page.goto(athlete + '/coaching', { waitUntil: 'networkidle' });
      await page.addStyleTag({ content: 'html { font-size: 200% !important; }' });
      await noOverflow(page, '200 %');
      await page.close();
    }

    // ── the plan adjusted by an AI (PF_COACHING_AI_URL: the athlete fixture with PF_COACHING_AI=1): « ajustée » in
    //    the days and the key, the week's sentence opening the adjusted day, the day's adjustment after « Prévu »,
    //    its undo redrawing the day, the options' line ──
    const aiUrl = process.env.PF_COACHING_AI_URL;
    if (aiUrl) {
      const page = await open(browser, { width: 393 });
      await page.goto(aiUrl + '/coaching', { waitUntil: 'networkidle' });
      // no sentence counting the adjusted sessions above the week (owner, 8 Dec 2026): the cell says « ajustée »
      assert.equal(await page.locator('#coach-weekline-ai').count(), 0);
      assert.doesNotMatch(await page.locator('.pf-cal-week-view').innerText(), /ajustées? automatiquement\./);
      const adjusted = page.locator('.pf-cal-week-view a.pf-cal-day', { hasText: 'ajustée' });
      assert.equal(await adjusted.count(), 1, 'one adjusted day this week');
      assert.match(await adjusted.getAttribute('aria-label'), /ajustée automatiquement/);
      await noOverflow(page, 'ai week');
      await shot(page, 'week-393-ai');
      await swap(page, () => adjusted.click());
      const detail = page.locator('#jour');
      const text = (await detail.innerText()).replace(/\s+/g, ' ');
      assert.match(text, /PRÉVU .*Ajustée automatiquement le \d+ \S+ Durée .*Pourquoi\s: .*Annuler cet ajustement .*Déplacer/i);
      assert.doesNotMatch(text, /Séance ajustée par l’IA/);
      assert.match(await detail.locator('.pf-cal-plan-t').innerText(), /118\W+138\s*bpm/, 'the AI’s heart-rate target in « Prévu »');
      await noOverflow(page, 'ai day');
      await page.addStyleTag({ content: '.pf-tabbar, .pf-top { visibility: hidden !important; }' });
      await detail.screenshot({ path: `${out}/day-ai-393.png` });
      await theme(page, true);
      await detail.screenshot({ path: `${out}/day-ai-393-dark.png` });
      await theme(page, false);
      // the options' line, then the undo (last: it changes the fixture)
      await page.locator('#coach-options-btn').click();
      await page.waitForTimeout(400);
      assert.match((await page.locator('#coach-opt-ai').innerText()).trim(), /^Ajustement par une IA\s+Activé$/, 'one line');
      const opt = await page.locator('#coach-opt-ai').boundingBox();
      assert.ok(opt.height < 70, 'the option on one line ' + opt.height);
      await page.screenshot({ path: `${out}/options-393-ai.png` });
      await page.keyboard.press('Escape');
      await page.waitForTimeout(300);
      const before = await detail.locator('.pf-cal-total').innerText();
      await swap(page, () => detail.getByRole('button', { name: 'Annuler cet ajustement' }).click());
      assert.match(await page.locator('#jour').innerText(), /ta séance/i, 'the undo said in the day');
      assert.notEqual(await page.locator('#jour .pf-cal-total').innerText(), before, '« Prévu » redrawn with the session restored');
      assert.equal(await page.locator('#jour .pf-adjust').count(), 0);
      assert.deepEqual(page.errors, [], 'ai: browser errors');
      await page.close();
    }

    // ── before and after, the same fixture: the page at 7388c07 (PF_COACHING_BEFORE, a screenshot) beside the new ──
    if (process.env.PF_COACHING_BEFORE && fs.existsSync(process.env.PF_COACHING_BEFORE)) {
      const page = await open(browser, { width: 2600, height: 1200 });
      const before = fs.readFileSync(process.env.PF_COACHING_BEFORE).toString('base64');
      const after = fs.readFileSync(`${out}/calendar-1280.png`).toString('base64');
      await page.setContent(`<body style="margin:0;display:flex;gap:40px;background:#888;font:24px sans-serif"><figure style="margin:0"><figcaption style="color:#fff;padding:8px">Avant (7388c07)</figcaption><img src="data:image/png;base64,${before}" style="width:1280px"></figure><figure style="margin:0"><figcaption style="color:#fff;padding:8px">Après</figcaption><img src="data:image/png;base64,${after}" style="width:1280px"></figure></body>`);
      await page.screenshot({ path: `${out}/before-after-1280.png`, fullPage: true });
      await page.close();
    }

    // ── the onboarding: the athlete's own (a race, a computed volume), then a new account end to end ──
    for (const dark of [false, true]) {
      const page = await open(browser, { width: 393, dark });
      await page.goto(athlete + '/coaching?refaire=1', { waitUntil: 'networkidle' });
      assert.ok(await page.getByText('Trail des Crêtes').first().isVisible());
      assert.match(await page.locator('#coach-base option:checked').innerText(), /^\dh\d\d$/, 'the computed volume');
      // her plan's own answers, and the week they make, drawn: a bar over each of her four days
      assert.deepEqual(await page.locator('[data-days] input:checked').evaluateAll(all => all.map(i => i.value)), ['0', '1', '3', '4', '6']);
      assert.equal(await page.locator('#coach-long').inputValue(), '6');
      assert.deepEqual((await previewBars(page)).map(([day]) => day), [0, 1, 3, 4, 6], 'a bar over each day chosen');
      assert.equal(await page.getByRole('button', { name: 'Refaire mon plan' }).isDisabled(), false);
      assert.equal(await page.getByText('Quand peux-tu courir').count(), 0, 'asked in « Mon agenda », not here');
      await noOverflow(page, 'onboarding');
      await shot(page, `athlete-393-onboarding${dark ? '-dark' : ''}`);
      await page.close();
    }
    // ── any account, with no plan, no activity and no race: Activités, then the questions ──
    for (const app of SHELLS) {
      const page = await open(browser, { width: 393, app });
      await page.goto(fresh + '/activities', { waitUntil: 'networkidle' });
      // the entry card: only where nothing else leads to Coaching, an app from before its native tab
      assert.equal(await page.locator('a.pf-coach-entry').count(), 1);
      assert.equal(await page.locator('a.pf-coach-entry').isVisible(), app === 'old', `activities${suffix(app)}: the entry card`);
      if (!app) assert.deepEqual(await page.locator('.pf-tabbar a').allInnerTexts(), ['Santé', 'Coaching', 'Courses', 'Activités']);
      await noOverflow(page, 'activities' + suffix(app));
      await shot(page, `activities-393${suffix(app) || '-site'}`);
      assert.deepEqual(page.errors, [], 'activities: browser errors');
      await page.close();
    }
    for (const width of [320, 393]) for (const dark of [false, true]) for (const app of SHELLS) {
      const key = `new account ${width}${dark ? ' dark' : ''}${suffix(app)}`;
      const page = await open(browser, { width, dark, app });
      await page.goto(fresh + '/coaching', { waitUntil: 'networkidle' });
      assert.equal(await page.locator('h1').innerText(), 'Coaching', key + ': no « bêta », no lead line');
      assert.equal(await page.locator('.pf-coach-head .pf-lead').count(), 0, key);
      assert.equal(await page.locator('a.pf-back[href="/activities"]').isVisible(), app === 'old', key + ': « ‹ Activités »');
      // out of the box: every answer is filled in and the plan is drawn — no race: « Progresser » chosen among the
      // three intents, its line under them, the races folded away; no history: five coarse volumes, 2 h chosen; the
      // default week (Tuesday, Thursday, Sunday), the long run on Sunday
      assert.deepEqual((await page.locator('.pf-coach-intent b').allInnerTexts()).map(t => t.trim()), ['Garder la forme', 'Progresser', 'Préparer une course'], key);
      assert.equal(await page.locator('input[name="intent"]:checked').getAttribute('value'), 'progresser', key);
      assert.equal(await page.locator('#coach-intent-line').count(), 0, key + ': each intent its word, its rules in « Comment ça marche »');
      assert.equal(await page.locator('#coach-races').isVisible(), false, key + ': no race to choose for « Progresser »');
      assert.equal(await page.locator('input[name="goal"]:checked').count(), 0, key);
      assert.equal(await page.locator('.pf-coach-level').count(), 0, key + ': the level is read, not shown');
      assert.equal(await page.locator('#coach-days-hint').innerText(), '', key + ': the days’ line speaks only when they need it');
      assert.deepEqual((await page.locator('.pf-coach-chip.is-wide').allInnerTexts()).map(t => t.replace(/\s+/g, ' ').trim()),
        ['1 h', '2 h', '3 h', '4 h', '5 h et +'], key);
      assert.equal(await page.locator('input[name="base"]:checked').getAttribute('value'), '120', key);
      assert.equal(await page.locator('#coach-base').count(), 0, key + ': no computed volume without a history');
      assert.deepEqual(await page.locator('[data-days] input:checked').evaluateAll(all => all.map(i => i.value)), ['1', '3', '6'], key);
      assert.deepEqual(await page.locator('[data-days] input').evaluateAll(all => all.map(i => i.getAttribute('aria-label'))), ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche'], key);
      assert.equal(await page.locator('#coach-long').inputValue(), '6', key);
      assert.deepEqual(await page.locator('#coach-long option').allInnerTexts(), ['mardi', 'jeudi', 'dimanche'], key + ': the long run among the days chosen');
      assert.equal(await page.locator('.pf-coach-error').count(), 0, key);
      assert.equal(await page.getByText('Quand peux-tu courir').count(), 0, key + ': asked in « Mon agenda », not here');
      // the week these answers make is drawn at once: a bar over each day chosen, its duration above it
      const drawn = await previewBars(page);
      assert.deepEqual(drawn.map(([day, kind]) => [day, kind]), [[1, 'easy'], [3, 'hard'], [6, 'long']], key + ': the first week');
      for (const [, , duration] of drawn) assert.match(duration, /^(\d+\smin|\dh\d\d)$/, key);
      assert.match(await page.locator('#coach-preview').getAttribute('aria-label'), /^Semaine du .+, 3 séances, \d heures?( \d\d)? : mardi : footing \d+ minutes ; jeudi : (séance|côtes) \d+ minutes ; dimanche : sortie longue \d+ minutes\.$/, key);
      const columns = await page.locator('.pf-coach-pv-col').evaluateAll(all => all.map(el => { const r = el.getBoundingClientRect(); return r.left + r.width / 2; }));
      const under = await page.locator('[data-days] .pf-coach-chip').evaluateAll(all => all.map(el => { const r = el.getBoundingClientRect(); return r.left + r.width / 2; }));
      assert.ok(columns.every((x, i) => Math.abs(x - under[i]) < 1.5), key + ': each day sits under its bar');
      assert.deepEqual((await page.locator('.pf-coach-pv-more .pf-coach-legend span').allInnerTexts()).map(t => t.trim()), ['Footing', 'Sortie longue', 'Séance'], key);
      assert.match(await page.locator('#coach-preview-first').innerText(), /^Première séance aujourd’hui\s: (Fartlek|Séance au seuil|Côtes courtes|Intervalles) \d+ min$/, key);
      const chips = await page.locator('.pf-coach-chip, .pf-coach-option, .pf-coach-intent').evaluateAll(all => all.filter(el => el.getClientRects().length).map(el => {
        const r = el.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height), Math.round(r.top)]; }));
      // 44 px tall; seven days side by side leave 33 px each at 320 px, 43 px at 393 px
      assert.deepEqual(chips.filter(([w, h]) => w < (width < 393 ? 32 : 40) || h < 44), [], key + ': 44 px choices');
      // each row of choices on one line: seven days, five volumes
      for (const [group, count] of [['[data-days]', 7], ['.pf-coach-volume', 5]]) {
        const tops = await page.locator(`${group} .pf-coach-chip`).evaluateAll(all => all.map(el => Math.round(el.getBoundingClientRect().top)));
        assert.equal(tops.length, count, key + ' ' + group);
        if (width >= 393) assert.equal(new Set(tops).size, 1, key + ': ' + group + ' on one line');
      }
      const submit = await page.getByRole('button', { name: 'Créer mon plan' }).boundingBox();
      assert.ok(submit.height >= 44 && submit.width > width * 0.8, key + ': the button');
      await noOverflow(page, key);
      if (width === 393) await shot(page, `new-393-onboarding${dark ? '-dark' : ''}${suffix(app)}`);
      // « Créer mon plan » is ready at once, within the first screen and a half
      const go = page.getByRole('button', { name: 'Créer mon plan' });
      assert.equal(await go.isDisabled(), false, key + ': ready at once');
      if (!app) assert.ok(submit.y + submit.height < 852 * 1.5, key + ': the button is near ' + Math.round(submit.y));
      if (width === 320 && !app) await shot(page, `new-320-onboarding${dark ? '-dark' : ''}`);
      if (width === 393 && !dark && !app) {
        // the plan reacts: a chip changed, the week is drawn again by the generator (a GET that writes nothing),
        // in place — 3 h on four days, a fourth bar; the long run's day follows the days
        await page.evaluate(() => { window.__same_document = true; });
        await redrawn(page, () => page.locator('.pf-coach-chip.is-wide input[value="180"]').check({ force: true }));
        const longer = await previewBars(page);
        assert.deepEqual(longer.map(([day]) => day), [1, 3, 6]);
        assert.notDeepEqual(longer, drawn, 'the durations follow the volume');
        await redrawn(page, () => page.locator('[data-days] input[value="5"]').check({ force: true }));
        assert.deepEqual((await previewBars(page)).map(([day]) => day), [1, 3, 5, 6], 'a bar on the day added');
        assert.equal(await page.locator('#coach-preview-said').innerText(), await page.locator('#coach-preview').getAttribute('aria-label'), 'the new week is said to a screen reader');
        assert.match(await page.locator('#coach-preview-said').innerText(), /, 4 séances, .* ; samedi : /);
        assert.deepEqual(await page.locator('#coach-long option').allInnerTexts(), ['mardi', 'jeudi', 'samedi', 'dimanche']);
        await redrawn(page, () => page.locator('[data-days] input[value="6"]').uncheck({ force: true }));
        assert.equal(await page.locator('#coach-long').inputValue(), '5', 'Sunday removed: the last day chosen');
        assert.equal((await previewBars(page)).find(([day]) => day === 5)[1], 'long');
        await page.locator('#coach-long').focus();
        await redrawn(page, () => page.locator('#coach-long').selectOption('1'));
        assert.equal((await previewBars(page)).find(([day]) => day === 1)[1], 'long', 'the long run on the day chosen');
        assert.equal(await page.evaluate(() => document.activeElement.id), 'coach-long', 'the focus stays on the control');
        assert.equal(await page.evaluate(() => window.__same_document), true, 'in place: no full reload');
        await noOverflow(page, key + ' changed');
        await shot(page, 'new-393-onboarding-changed');
        // seven days: the button waits and the line under the days says why (the week's place stays empty); one
        // day: the same, in its own words
        for (const day of ['0', '2', '4', '6']) await redrawn(page, () => page.locator(`[data-days] input[value="${day}"]`).check({ force: true }));
        assert.equal(await go.isDisabled(), true, 'seven days: the button waits');
        assert.equal(await page.locator('#coach-days-hint').innerText(), 'Garde un jour de repos : 6 jours au plus.');
        assert.ok((await page.locator('#coach-days-hint').getAttribute('class')).includes('pf-coach-error'));
        assert.equal((await previewBars(page)).length, 0);
        assert.equal(await page.locator('#coach-preview .pf-coach-pv-msg').count(), 0, 'said once, under the days');
        await shot(page, 'new-393-onboarding-seven');
        for (const day of ['0', '1', '3', '4', '5', '6']) await redrawn(page, () => page.locator(`[data-days] input[value="${day}"]`).uncheck({ force: true }));
        assert.equal(await go.isDisabled(), true, 'one day is not enough');
        assert.equal(await page.locator('#coach-days-hint').innerText(), 'Choisis au moins 2 jours.');
        // nothing was written by all of this: the account still has no plan
        assert.equal((await (await fetch(fresh + '/coaching/calendar', { headers: { 'HX-Request': 'true' } })).status), 404, 'no plan yet');
        // a form posted all the same (no JavaScript) says what is missing, in place (answered 200: the app's shell
        // replaces a 4xx document), and keeps the answers
        const posted = page.waitForResponse(r => r.url().endsWith('/coaching/plan'));
        await page.evaluate(() => document.getElementById('coach-onb').submit());
        assert.equal((await posted).status(), 200);
        await page.locator('.pf-coach-error[role="alert"]').waitFor();
        assert.match(await page.locator('.pf-coach-error[role="alert"]').innerText(), /jour/i);
        assert.deepEqual(await page.locator('[data-days] input:checked').evaluateAll(all => all.map(i => i.value)), ['2'], 'the day is kept');
        assert.equal(await page.locator('input[name="base"]:checked').getAttribute('value'), '180', 'the answer is kept');
        await noOverflow(page, key + ' error');
        await shot(page, 'new-393-onboarding-error');
      }
      assert.deepEqual(page.errors, [], key + ': browser errors');
      await page.close();
    }
    {
      // « Ma séance fixe » is not asked on the start screen (owner, 8 Dec 2026: the plan reads a weekly hard session
      // by itself, and updates when a run is not the planned session)
      const page = await open(browser, { width: 393 });
      await page.goto(fresh + '/coaching', { waitUntil: 'networkidle' });
      assert.equal(await page.locator('label.pf-coach-fixed-toggle, [data-fixed-body], [name^="fixed_"]').count(), 0, 'new account: no fixed-session question');
      assert.deepEqual(page.errors, [], 'new account, no fixed question: browser errors');
      await page.close();
    }
    {
      // an app from before the tab: by the card; then the plan is made
      const page = await open(browser, { width: 393, app: 'old' });
      await page.goto(fresh + '/activities', { waitUntil: 'networkidle' });
      const entry = page.locator('a.pf-coach-entry');
      const first = await page.locator('.pf-activities > *').nth(1).getAttribute('class');
      assert.match(first, /pf-coach-entry/, 'at the top');
      await entry.click();
      await page.waitForURL('**/coaching');
      // out of the box: one tap makes the plan proposed, and the page opens on today's session
      const announced = await page.locator('#coach-preview-first b').innerText();
      await noOverflow(page, 'new onboarding');
      await page.getByRole('button', { name: 'Créer mon plan' }).click();
      await page.waitForURL('**/coaching');
      assert.equal(await page.locator('.pf-cal-month-view').isVisible(), true, 'the month, on a phone too');
      assert.equal(await sighted(page.locator('.pf-coach-goal')), 'Progresser', 'no race: the intent’s word alone');
      assert.equal(await page.locator('.pf-cal-bar.is-race').count(), 0, 'no race: no race week on the strip');
      assert.match(await page.locator('#coach-day-h').innerText(), /^Aujourd’hui · /);
      assert.equal((await page.locator('#jour .pf-cal-stitle').first().innerText()).replace(/\s+/g, ' ').split(' Fait')[0], announced.replace(/ \d.*$/, ''), 'the first session announced');
      assert.deepEqual(await seen(page, '#coach-main .pf-btn-primary'), ['C’est fait']);
      await noOverflow(page, 'new plan');
      await shot(page, 'new-393-plan-app-old');
      // « C’est fait »: one tap, in place; the five labelled levels right there
      await swap(page, () => page.locator('[id^="coach-done-"]').click());
      assert.deepEqual(await page.locator('#ressenti [data-feel] span').allInnerTexts(), ['Très facile', 'Facile', 'Bien', 'Dur', 'Très dur']);
      assert.match(await page.locator('#jour .pf-cal-status').innerText(), /^Fait · /);
      assert.ok((await seen(page, '#jour .pf-cal-actions :is(button, summary, a)')).includes('Ajouter une note'));
      assert.equal(await page.locator('[id^="coach-reset-"]').innerText(), 'Annuler « fait »');
      await targets(page, 'ticked by hand');
      await noOverflow(page, 'ticked by hand');
      assert.deepEqual(page.errors, [], 'onboarding: browser errors');
      await page.close();
    }
    {
      // an account with a running habit and no plan: its own days ticked, its usual long-run day, its next race,
      // its computed volume — and the week all of it makes
      const as = who => fetch(`${fresh}/__preview/coaching/as/${who}`, { method: 'POST' }).then(r => r.json());
      assert.deepEqual(await as('habit'), { synthetic: true, as: 'habit' });
      for (const dark of [false, true]) {
        const page = await open(browser, { width: 393, dark });
        await page.goto(fresh + '/coaching', { waitUntil: 'networkidle' });
        assert.deepEqual(await page.locator('[data-days] input:checked').evaluateAll(all => all.map(i => i.value)), ['0', '2', '5'], 'the days he runs');
        assert.equal(await page.locator('#coach-long').inputValue(), '5', 'his usual long-run day');
        assert.equal(await page.locator('input[name="goal"]:checked + span b').innerText(), 'Semi des Vignes', 'his next race');
        assert.match(await page.locator('#coach-base option:checked').innerText(), /^2h5\d|^3h0\d$/, 'his computed volume');
        assert.deepEqual((await previewBars(page)).map(([day, kind]) => [day, kind]), [[0, 'easy'], [2, 'hard'], [5, 'long']]);
        assert.equal(await page.getByRole('button', { name: 'Créer mon plan' }).isDisabled(), false);
        await noOverflow(page, 'habit onboarding');
        await shot(page, `habit-393-onboarding${dark ? '-dark' : ''}`);
        assert.deepEqual(page.errors, [], 'habit onboarding: browser errors');
        await page.close();
      }
      const wide = await open(browser, { width: 1280, height: 900 });
      await wide.goto(fresh + '/coaching', { waitUntil: 'networkidle' });
      await noOverflow(wide, 'habit onboarding desktop');
      await shot(wide, 'habit-1280-onboarding');
      await wide.close();
      await as('new');
    }
    {
      // the owner's story: a new account opens Coaching, adds « 10 km du lac d’Annecy » on 24 April 2027 — 10 km, no
      // GPX file —, keeps two days (Tuesday and Sunday) and gets a plan in the calendar
      const as = who => fetch(`${fresh}/__preview/coaching/as/${who}`, { method: 'POST' }).then(r => r.json());
      assert.deepEqual(await as('story'), { synthetic: true, as: 'story' });
      // (the plan is made at the last one: 393 px, light)
      for (const [width, dark] of [[320, false], [320, true], [393, true], [393, false]]) {
        const key = `story ${width}${dark ? ' dark' : ''}`;
        const page = await open(browser, { width, dark });
        await page.goto(fresh + '/coaching', { waitUntil: 'networkidle' });
        await redrawn(page, () => page.locator('input[name="intent"][value="course"]').check({ force: true }));
        assert.equal(await page.locator('#coach-races').isVisible(), true, key);
        assert.equal(await page.locator('#coach-goal-new').isChecked(), true, key + ': no race yet: « Ajouter une course », open');
        assert.equal(await page.locator('#coach-newrace').isVisible(), true, key);
        assert.equal(await page.getByRole('button', { name: 'Créer mon plan' }).isDisabled(), true, key + ': waits for the race');
        await page.locator('#race-name').fill('10 km du lac d’Annecy');
        await page.locator('#race-date').fill('2027-04-24');
        await redrawn(page, async () => { await page.locator('#race-km').fill('10'); await page.locator('#race-km').blur(); });
        await redrawn(page, () => page.locator('[data-days] input[value="3"]').uncheck({ force: true }));
        assert.deepEqual(await page.locator('[data-days] input:checked').evaluateAll(all => all.map(i => i.value)), ['1', '6'], key);
        assert.deepEqual((await previewBars(page)).map(([day, kind]) => [day, kind]), [[1, 'hard'], [6, 'long']], key + ': a session with rhythm and a long run');
        assert.equal(await page.locator('.pf-coach-pv-lines').count(), 0, key + ': the rules of two days and « pour finir » are in « Comment ça marche »');
        assert.equal(await page.locator('#coach-goal-new + span small').count(), 0, key + ': « Ajouter une course » alone');
        assert.equal(await page.getByRole('button', { name: 'Créer mon plan' }).isDisabled(), false, key);
        const chips = await page.locator('.pf-coach-chip, .pf-coach-option, .pf-coach-intent, #coach-newrace .pf-input').evaluateAll(all => all.filter(el => el.getClientRects().length).map(el => {
          const r = el.getBoundingClientRect(); return [el.id || el.className, Math.round(r.width), Math.round(r.height)]; }));
        assert.deepEqual(chips.filter(([, w, h]) => w < (width < 393 ? 32 : 40) || h < 44), [], key + ': 44 px choices');
        await noOverflow(page, key);
        await shot(page, `story-${width}-onboarding${dark ? '-dark' : ''}`);
        if (width === 393 && !dark) {
          await page.getByRole('button', { name: 'Créer mon plan' }).click();
          await page.waitForURL('**/coaching');
          assert.match(await page.locator('.pf-coach-goal').innerText(), /10 km du lac d’Annecy/);
          assert.equal(await sighted(page.locator('.pf-coach-goal-time')), '55 min');
          assert.equal(await page.locator('.pf-coach-goal-time .sr-only').textContent(), 'Environ ', 'where the time comes from, spoken');
          assert.equal(await page.locator('a.pf-coach-goal-time').count(), 0, 'no race page to link to');
          assert.equal(await page.locator('.pf-coach-level').count(), 0, 'no level line');
          await noOverflow(page, 'story plan');
          await shot(page, 'story-393-plan');
          await theme(page, true); await shot(page, 'story-393-plan-dark'); await theme(page, false);
          // no run, no maximum: the long run's ticket says where the maximum is confirmed, nothing else
          {
            const sunday = new Date(fixture.day + 'T00:00:00Z'); sunday.setUTCDate(sunday.getUTCDate() + 3);
            await page.goto(fresh + '/coaching?d=' + sunday.toISOString().slice(0, 10), { waitUntil: 'networkidle' });
            const link = page.locator('#jour a[href="/settings#max-heart-rate"]');
            assert.equal(await link.innerText(), 'Confirme ta FC max');
            assert.ok((await link.boundingBox()).height >= 44, 'a 44 px target');
            assert.doesNotMatch(await page.locator('#jour .pf-cal-plan-t').innerText(), /bpm|\/km/, 'no value');
            // no number at all: the talk-test sentence is the target (owner, 24 Nov 2026)
            assert.match(await page.locator('#jour .pf-cal-plan-t td:last-child').first().innerText(), /(Très facile|Facile)\s?:/, 'no numbers: the sentence stays');
            await page.locator('#jour').screenshot({ path: `${out}/cible-393-nodata.png` });
            const small = await open(browser, { width: 320 });
            await small.goto(fresh + '/coaching?d=' + sunday.toISOString().slice(0, 10), { waitUntil: 'networkidle' });
            await noOverflow(small, 'no data 320');
            await small.close();
          }
          await page.goto(fresh + '/coaching?d=2027-04-24', { waitUntil: 'networkidle' });
          assert.match(await page.locator('#jour .pf-cal-stitle').first().innerText(), /Course|10 km/);
          await shot(page, 'story-393-race-day');
          await page.goto(fresh + '/coaching', { waitUntil: 'networkidle' });
          await page.locator('#coach-options-btn').click();
          await page.locator('#coach-opt-how').click();
          assert.match(await page.locator('#coach-tool-how').innerText(), /Deux jours par semaine : une séance avec du rythme/);
          await page.screenshot({ path: `${out}/story-393-how.png` });
          await page.goto(fresh + '/coaching?vue=mois&m=2027-04', { waitUntil: 'networkidle' });
          await shot(page, 'story-393-april');
          await page.goto(fresh + '/coaching?refaire=1', { waitUntil: 'networkidle' });
          assert.equal(await page.locator('input[name="goal"][value="race"]').isChecked(), true, 'its race, chosen again');
          await shot(page, 'story-393-redo');
        }
        assert.deepEqual(page.errors, [], key + ': browser errors');
        await page.close();
      }
      await as('new');
    }

    console.log('coaching visuals: ok, screenshots in ' + out);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
