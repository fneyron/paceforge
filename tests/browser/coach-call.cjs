// The coach's call (services/coach_call.py, static/js/coach-call.js): /coaching?appel=1 rings over Coaching, one picks
// up, the coach speaks, one answers, he hangs up and the session opens; refused, the page is as it was.
// Start: python -m uvicorn tests.browser.coaching_preview:app --host 127.0.0.1 --port 8961
// Run with Playwright installed: node tests/browser/coach-call.cjs
// On a computer, an Android phone and an iPhone (WebKit; PF_BROWSERS=ordinateur,android without it).
const playwright = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.PF_PREVIEW_URL || 'http://127.0.0.1:8961';
const out = process.env.PF_CALL_SCREENSHOTS;
const { devices } = playwright;
const PLACES = { ordinateur: ['chromium', { viewport: { width: 1280, height: 900 } }], android: ['chromium', devices['Pixel 7']],
  iphone: ['webkit', devices['iPhone 15']] };
async function run(name) {
  const [engine, options] = PLACES[name];
  const browser = await playwright[engine].launch();
  const page = await browser.newPage({ ...options, ...(out ? { deviceScaleFactor: 2 } : {}) }), errors = [];
  page.setDefaultTimeout(8000);
  page.on('pageerror', e => errors.push(e.message));
  const shot = async what => { if (out) await page.screenshot({ path: `${out}/${what}-${name}.png` }); };
  // the lines are short here: no sound is played in this browser, the words stay 2.5 s
  await page.goto(base + '/coaching?appel=1', { waitUntil: 'networkidle' });
  const call = page.locator('#coach-call');
  await call.waitFor();
  assert.equal(new URL(page.url()).search, '', 'the address is Coaching again: a reload does not ring twice');
  assert.ok(await call.evaluate(n => n.classList.contains('is-ringing')));
  assert.ok(await page.locator('#coach-call-yes').isVisible() && await page.locator('#coach-call-no').isVisible());
  assert.ok(!(await page.locator('#coach-call-answers').isVisible()));
  const box = await call.boundingBox(), view = page.viewportSize();
  assert.ok(box.x >= 0 && box.y >= 0 && box.x + box.width <= view.width + 1 && box.y + box.height <= view.height + 1, 'on screen: ' + JSON.stringify(box));
  const keys = await page.locator('#coach-call-yes svg').boundingBox();
  assert.ok(keys.y + keys.height <= view.height, 'the keys are in sight');
  await shot('1-sonne');
  const session = await page.locator('#coach-call-session').count();
  await page.locator('#coach-call-yes').click();
  assert.ok(await call.evaluate(n => n.classList.contains('is-talking')));
  assert.match(await page.locator('#coach-call-line').innerText(), /C’est ton coach/);
  if (session) {
    await page.locator('#coach-call.is-asking').waitFor({ timeout: 25000 });
    assert.equal(await page.locator('#coach-call-no').innerText(), 'Raccrocher');
    await shot('2-repond');
    await page.locator('#coach-call-go').click();
    assert.match(await page.locator('#coach-call-line').innerText(), /régale-toi/);
    await call.waitFor({ state: 'detached', timeout: 25000 });
    if (name !== 'ordinateur') await page.waitForFunction(() => document.querySelectorAll('.pf-cal-session.is-open').length === 1);
  } else await call.waitFor({ state: 'detached', timeout: 25000 });
  // refused: nothing happens, the page is there
  await page.goto(base + '/coaching?appel=1', { waitUntil: 'networkidle' });
  await call.waitFor();
  await page.locator('#coach-call-no').click();
  assert.equal(await call.count(), 0);
  assert.equal(await page.locator('.pf-cal-session.is-open').count(), 0);
  assert.equal(await page.locator('html.pf-call-open').count(), 0);
  // the spoken call (the accounts the coach talks with): picked up, the live conversation begins, his words show, and
  // hanging up ends it. ElevenLabs' client is a stand-in here: no call is paid for by a test
  let started = null, ended = 0, voice = 200;
  await page.exposeFunction('pfVoiceStarted', options => { started = options; });
  await page.exposeFunction('pfVoiceEnded', () => { ended += 1; });
  await page.route('**/coaching/appel', async route => {
    const r = await route.fetch();
    await route.fulfill({ response: r, body: (await r.text()).replace('id="coach-call"', 'id="coach-call" data-voice="1"') });
  });
  await page.route('**/coaching/appel/voix', route => voice === 200
    ? route.fulfill({ json: { agent: 'agent_test', seconds: 120, seance: 'Footing 45 min', etat: 'à faire aujourd’hui' } })
    : route.fulfill({ status: voice, body: '' }));
  await page.route('**/static/js/vendor/elevenlabs/client.js*', route => route.fulfill({ contentType: 'text/javascript', body: `
    window.ElevenLabsClient = { Conversation: { startSession: async function (o) {
      window.pfVoiceStarted({ agentId: o.agentId, connectionType: o.connectionType, dynamicVariables: o.dynamicVariables, workletPaths: o.workletPaths });
      setTimeout(function () { o.onModeChange({ mode: 'speaking' }); o.onMessage({ source: 'ai', message: 'Alors, ce footing ?' }); }, 50);
      return { endSession: function () { window.pfVoiceEnded(); } };
    } } };` }));
  await page.goto(base + '/coaching?appel=1', { waitUntil: 'networkidle' });
  await call.waitFor();
  await page.locator('#coach-call-yes').click();
  await page.locator('#coach-call.is-live.is-speaking').waitFor();
  assert.equal(await page.locator('#coach-call-line').innerText(), 'Alors, ce footing ?');
  assert.equal(started.agentId, 'agent_test');
  assert.equal(started.connectionType, 'websocket');
  assert.deepEqual(started.dynamicVariables, { seance: 'Footing 45 min', etat: 'à faire aujourd’hui' });
  assert.match(started.workletPaths.rawAudioProcessor, /^\/static\/js\/vendor\/elevenlabs\/rawAudioProcessor\.js/);
  assert.ok(!(await page.locator('#coach-call-answers').isVisible()), 'one talks: no buttons');
  await shot('3-en-ligne');
  await page.locator('#coach-call-no').click();
  assert.equal(await call.count(), 0);
  await page.waitForFunction(() => true);
  assert.equal(ended, 1, 'hanging up ends the conversation');
  // the day's calls are spent: the recorded call, as for everyone
  voice = 429;
  await page.goto(base + '/coaching?appel=1', { waitUntil: 'networkidle' });
  await call.waitFor();
  await page.locator('#coach-call-yes').click();
  await page.waitForFunction(() => /C’est ton coach/.test(document.querySelector('#coach-call-line').textContent));
  assert.ok(!(await call.evaluate(n => n.classList.contains('is-live'))));
  await page.locator('#coach-call-no').click();
  assert.deepEqual(errors, []);
  await browser.close();
  console.log(`the coach's call (${name}${session ? '' : ', a rest day'}): ok`);
}
(async () => {
  for (const name of (process.env.PF_BROWSERS || 'ordinateur,android,iphone').split(',')) await run(name);
})().catch(e => { console.error(e); process.exit(1); });
