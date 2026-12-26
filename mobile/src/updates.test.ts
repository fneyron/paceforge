import { test } from 'node:test';
import assert from 'node:assert/strict';
import { AWAY_MS, createUpdates, LOOK_MS } from './updates';

function app({ found = true, fails = false } = {}) {
  const s = { now: 1e12, looks: 0, uses: 0, idle: true, found, fails, onWait: () => {} };
  const state = createUpdates({ look: async () => { s.looks++; if (s.fails) throw new Error('offline'); return s.found; },
    restart: async () => { s.uses++; }, idle: () => s.idle, now: () => s.now, wait: async () => s.onWait() });
  const away = async (ms: number) => { await state('background'); s.now += ms; await state('active'); };
  return { s, state, away };
}

test('found on screen, used only on a return after a while', async () => {
  const { s, state, away } = app();
  await state('active');
  assert.deepEqual([s.looks, s.uses], [1, 0], 'never under the fingers');
  await away(AWAY_MS - 1);
  assert.equal(s.uses, 0, 'a short absence keeps the page');
  await away(AWAY_MS);
  assert.equal(s.uses, 1);
});

test('nothing under way is lost', async () => {
  const { s, state, away } = app();
  await state('active');
  s.idle = false; await away(AWAY_MS);
  assert.equal(s.uses, 0);
  s.idle = true; await away(AWAY_MS);
  assert.equal(s.uses, 1, 'the next return');
});

test('a tapped notification, told just after the return, wins', async () => {
  const { s, state, away } = app();
  await state('active');
  s.onWait = () => { s.idle = false; };
  await away(AWAY_MS);
  assert.equal(s.uses, 0);
});

test('put away again while it settles: not restarted in the background', async () => {
  const { s, state, away } = app();
  await state('active');
  s.onWait = () => { void state('background'); };
  await away(AWAY_MS);
  assert.equal(s.uses, 0);
});

test('« inactive » (a system sheet) is not an absence', async () => {
  const { s, state } = app();
  await state('active'); await state('inactive'); s.now += AWAY_MS; await state('active');
  assert.equal(s.uses, 0);
});

test('asked at most every quarter of an hour, again after a failure', async () => {
  const { s, state, away } = app({ fails: true });
  await state('active'); await away(1000);
  assert.equal(s.looks, 1);
  s.fails = false; await away(LOOK_MS);
  assert.deepEqual([s.looks, s.uses], [2, 0]);
  await away(AWAY_MS);
  assert.equal(s.uses, 1);
});
