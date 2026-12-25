// Synthetic preview only. Run with the same server as iphone-ux.cjs.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8853';
const output = process.env.PF_HEALTH_SCREENSHOTS || '/tmp/paceforge-health-visuals';
const required = ['#sommeil-detail [data-range-panel]:not([hidden]) figure',
  '#vfc figure', '#fc figure', '#tendance-weight figure'];  // Charge cumulée: an ECharts box (2026-12-21)

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [320, 393]) for (const scale of [1, 2]) for (const dark of [false, true]) {
      const page = await browser.newPage({ viewport: { width, height: 852 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce' });
      const errors = []; page.on('pageerror', error => errors.push(error.message));
      await page.addInitScript(() => { window.ReactNativeWebView = { postMessage() {} }; window.paceforgeNativeRefresh = 2; });
      await page.goto(base + '/sante', { waitUntil: 'networkidle' });
      // the 30-night charts open under their Tendances line (owner, 2026-12-18): open them all to look at them
      await page.evaluate(({ scale, dark }) => {
        document.documentElement.style.fontSize = 16 * scale + 'px';
        document.documentElement.classList.toggle('pf-large-text', scale >= 1.4);
        document.documentElement.classList.toggle('dark', dark);
      }, { scale, dark });
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      const mode = dark ? 'dark' : 'light', capture = `${width}-${scale}-${mode}`;
      const label = `${width}px/${scale * 100}%/${mode}`;
      assert.equal(await page.locator('#synthese-sante').count(), 0, `${label}: the card of signals left the page`);
      // (the fixture's race, 20 days back, is outside the 14 days the curves draw now: no race line to check)
      // the audit (2026-10): the ring's word agrees, the legends show what is drawn in its colours, one (i) place
      assert.match(await page.locator('.pf-ring-recup .pf-ring-sub').innerText(), /^habituelle$/, `${label}: the recovery ring's word`);
      assert.equal(await page.locator('#sommeil-detail .pf-viz-legend').count(), 0, `${label}: the ring names the phases once`);
      // Coaching's palette (owner, 4 Dec 2026): the rings, the night line and the page read the shared tokens
      assert.deepEqual(await page.evaluate(() => {
        const root = getComputedStyle(document.documentElement), rgb = name => `rgb(${root.getPropertyValue(name).trim().split(/\s+/).join(', ')})`;
        const stroke = sel => getComputedStyle(document.querySelector(sel)).stroke;
        return [stroke('.pf-ring-sommeil .pf-ring-arc') === rgb('--pf-tone-long'), stroke('.pf-ring-recup .pf-ring-arc') === rgb('--pf-state-ok'),
          stroke('.pf-ring-entrainement .pf-ring-arc') === rgb('--pf-tone-race'), stroke('#vfc .pf-viz-line') === rgb('--pf-tone-race'),
          getComputedStyle(document.body).backgroundColor === rgb('--pf-bg')];
      }), [true, true, true, true, true], `${label}: the rings, the night line and the page wear Coaching's tokens`);
      // one (i) for the page (owner, 2026-12-24): its guide opens and closes
      assert.equal(await page.locator('.pf-help').count(), 0, `${label}: no (i) on a card`);
      await page.locator('.pf-guide-open').click();
      assert.ok(await page.locator('#sante-guide').isVisible(), `${label}: the guide opens`);
      await page.locator('[data-guide-close]').click();
      assert.ok(!await page.locator('#sante-guide').isVisible(), `${label}: the guide closes`);
      // the (i) beside a chart's name opens its drawing alone (owner, 2026-12-25), the page's (i) all of them. At every
      // phone width: at 402px the words once stayed on the drawing's line, cut by the edge (the owner's iPhone)
      const guide = page.locator('#sante-guide'), size = page.viewportSize();
      const inside = () => guide.evaluate(g => { const w = g.getBoundingClientRect(); return g.scrollWidth <= g.clientWidth + 1
        && [...g.querySelectorAll('.pf-guide-one *')].every(n => { const r = n.getBoundingClientRect(); return !r.width || (r.left >= w.left && r.right <= w.right + 1); }); });
      assert.equal(await page.locator('.pf-guide-info').count(), await page.locator('#sante-guide [data-note]').count(), `${label}: every drawing has its (i) beside a name`);
      for (const w of [320, 360, 375, 393, 402, 430, 440]) {
        await page.setViewportSize({ width: w, height: size.height });
        await page.locator('.pf-guide-info[data-guide-only="VFC"]').click();
        assert.equal(await guide.locator('h2').innerText(), 'VFC', `${label}, ${w}px: the sheet wears the chart's name`);
        assert.equal(await guide.locator('[data-note]').evaluateAll(ns => ns.filter(n => n.checkVisibility()).length), 0, `${label}, ${w}px: its drawing alone`);
        const [draw, words] = [await guide.locator('.pf-guide-one svg').boundingBox(), await guide.locator('.pf-guide-words').boundingBox()];
        assert.ok(words.y >= draw.y + draw.height, `${label}, ${w}px: the words sit under the drawing`);
        assert.ok(await inside(), `${label}, ${w}px: nothing is cut by the edge`);
        await guide.getByText('En savoir plus').click();
        assert.ok(await inside(), `${label}, ${w}px: nor in the long text`);
        await page.keyboard.press('Escape');
      }
      await page.setViewportSize(size);
      await page.locator('.pf-guide-open').click();
      assert.equal(await guide.locator('h2').innerText(), 'Lire mes graphiques', `${label}: the page's (i) shows them all again`);
      assert.ok(await guide.locator('[data-note]').evaluateAll(ns => ns.every(n => n.checkVisibility())), `${label}: every drawing is back`);
      await page.keyboard.press('Escape');
      // the manual feel is gone (2026-10-31): the fixture's stored answers show nowhere
      assert.equal(await page.locator('#ressenti, #ressenti-courbe, .pf-feel-chip, .pf-feel-dot').count(), 0, `${label}: no feel left on the page`);
      assert.doesNotMatch(await page.locator('#main-content').innerText(), /Ressenti/, `${label}: no feel left on the page`);
      await page.evaluate(() => window.paceforgeRememberPage());
      assert.deepEqual(await page.evaluate(() => {
        const key = 'pf-view:' + document.querySelector('#main-content').dataset.account + ':/sante';
        return JSON.parse(sessionStorage.getItem(key)).charts;
      }), {}, `${label}: untouched defaults must follow the newest measurement on the next visit`);
      for (const selector of required) {
        assert.ok(await page.locator(selector).count(), `${label}: missing main graph ${selector}`);
        for (const figure of await page.locator(selector).all()) assert.ok(await figure.isVisible(), `${label}: folded main graph ${selector}`);
      }
      assert.ok(await page.locator('#recuperation .pf-signal').first().isVisible(), `${label}: the night's rows`);
      if (await page.locator('#forme').count()) assert.ok(await page.locator('#forme figure').isVisible(), `${label}: fitness graph folded`);
      assert.ok(await page.locator('.pf-phases-legend').isVisible(), `${label}: sleep phases missing from the fixture`);
      for (const selector of ['#comprendre-indicateurs']) {
        if (await page.locator(selector).count()) assert.equal(await page.locator(selector).evaluate(el => el.open), false, `${label}: secondary information opens by default`);
      }
      await page.screenshot({ path: `${output}/health-default-${capture}.png`, fullPage: true });
      await page.screenshot({ path: `${output}/health-top-${capture}.png` });
      await page.locator('.pf-dials').screenshot({ path: `${output}/dials-${capture}.png` });
      assert.match(await page.locator('.pf-ring-recup .pf-ring-value').innerText(), /^100\s*%$/, `${label}: fixture must exercise a three-digit index, in % like the two other rings`);
      // Every available main chart keeps a visible date and accessible value on selection.
      for (const selector of required) for (const figure of await page.locator(selector).all()) {
        const selected = await figure.evaluate(fig => {
          const data = JSON.parse(fig.querySelector('.pf-viz-data').textContent), input = fig.querySelector('.pf-viz-range');
          if (!input || !data.d?.length) return null;
          const index = Math.max(0, data.d.length - 3);
          input.value = index; input.dispatchEvent(new Event('input'));
          return { expected: data.a[index], date: fig.classList.contains('pf-viz-quiet') ? (data.selectionDates || data.dateLabels)[index] : data.r[index][2], key: fig.dataset.vizKey };
        });
        if (!selected) continue;
        assert.equal(await figure.locator('.pf-viz-range').getAttribute('aria-valuetext'), selected.expected, `${label}: ${selected.key} accessible selection`);
        assert.ok((await figure.locator('.pf-viz-read').innerText()).includes(selected.date), `${label}: ${selected.key} selected date is not visible`);
      }
      const failures = await page.evaluate(() => {
        const failures = [], visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
        const rect = el => el.getBoundingClientRect();
        const overlap = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
        if (document.documentElement.scrollWidth > innerWidth + 1) failures.push('page overflows horizontally');
        for (const ring of document.querySelectorAll('.pf-ring')) {
          const dial = rect(ring.querySelector('.pf-ring-dial'));
          const value = ring.querySelector('.pf-ring-value'), range = document.createRange();
          range.selectNodeContents(value);
          const text = range.getBoundingClientRect(), inset = dial.width * .08;
          if (text.left < dial.left + inset - 1 || text.right > dial.right - inset + 1 || text.top < dial.top + inset - 1 || text.bottom > dial.bottom - inset + 1) failures.push(`dial value touches its arc: ${value.textContent}`);
          const labels = [...ring.querySelectorAll('.pf-ring-label, .pf-ring-sub, .pf-ring-note')].filter(visible);
          for (const [index, label] of labels.entries()) {
            if (overlap(dial, rect(label))) failures.push(`dial overlaps label: ${label.textContent}`);
            for (const other of labels.slice(index + 1)) if (overlap(rect(label), rect(other))) failures.push(`dial labels overlap: ${label.textContent}`);
            const walker = document.createTreeWalker(label, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) for (const word of walker.currentNode.textContent.matchAll(/\S+/g)) {
              range.setStart(walker.currentNode, word.index); range.setEnd(walker.currentNode, word.index + word[0].length);
              if (range.getClientRects().length > 1) failures.push(`dial label breaks inside a word: ${word[0]}`);
            }
          }
        }
        for (const legend of document.querySelectorAll('.pf-viz-legend, .pf-phases-legend')) {
          if (!visible(legend)) continue;
          const box = rect(legend), items = [...legend.children].filter(visible);
          for (const [index, item] of items.entries()) {
            const itemBox = rect(item);
            if (itemBox.left < box.left - 1 || itemBox.right > box.right + 1 || item.scrollWidth > item.clientWidth + 1) failures.push(`legend overflows: ${item.textContent.trim()}`);
            for (const other of items.slice(index + 1)) if (overlap(itemBox, rect(other))) failures.push(`legend items overlap: ${item.textContent.trim()}`);
          }
          const figure = legend.closest('figure'), plot = figure?.querySelector('.pf-viz-plot');
          if (plot && overlap(box, rect(plot))) failures.push(`legend overlaps plot: ${figure.dataset.vizKey}`);
          for (const readout of figure?.querySelectorAll('.pf-viz-l1, .pf-viz-l2') || []) {
            if (visible(readout) && overlap(box, rect(readout))) failures.push(`legend overlaps selected value/date: ${figure.dataset.vizKey}`);
          }
        }
        return failures;
      });
      assert.deepEqual(failures, [], `${label}: graph layout regressions`);
      await page.evaluate(() => scrollTo({ top: 0, behavior: 'instant' }));
      await page.screenshot({ path: `${output}/health-selected-${capture}.png`, fullPage: true });
      await page.locator('#vfc').screenshot({ path: `${output}/hrv-selected-${capture}.png` });
      await page.locator('#sommeil').screenshot({ path: `${output}/sleep-selected-${capture}.png` });
      await page.locator('#vfc .pf-viz-range').dispatchEvent('keydown', { key: 'Escape' });
      const reset = await page.locator('#vfc figure').evaluate(fig => {
        const data = JSON.parse(fig.querySelector('.pf-viz-data').textContent);
        window.paceforgeRememberPage();
        const key = 'pf-view:' + document.querySelector('#main-content').dataset.account + ':/sante';
        return { expected: data.rest && data.sel >= data.a.length ? data.restA : data.a[data.sel], actual: fig.querySelector('input').getAttribute('aria-valuetext'),
          pinned: fig.dataset.vizKey in JSON.parse(sessionStorage.getItem(key)).charts };
      });
      assert.equal(reset.actual, reset.expected, `${label}: Escape returns to the latest measurement`);
      assert.equal(reset.pinned, false, `${label}: returning to the latest measurement must not pin its date`);
      assert.deepEqual(errors, [], `${label}: browser errors`);
      await page.close();
    }
    console.log('Health visuals: no card of signals, the ring word, legends in the series colours, (i) on the right, no feel, main plots, dated selections and readable index/legends at 320/393px, 100/200% text, light/dark passed.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
