import { test } from 'node:test';
import assert from 'node:assert/strict';
import { HEALTH_MISSING, HEALTH_UNSUPPORTED } from './health-read';
import { createProblems, kindOf, Problem } from './problems';

const ADRIEN = 'La connexion au compte prend trop de temps. Vérifie le réseau ou connecte-toi, puis réessaie.';
function phone({ token = null as string | null, up = true, files = {} as Record<string, string> } = {}) {
  const posts: { body: Problem; token: string | null }[] = [], state = { token, up, now: Date.UTC(2026, 11, 25, 13, 20) };
  const slot = (name: string) => ({ read: () => files[name] ?? null, write: (text: string) => { files[name] = text; }, clear: () => { delete files[name]; } });
  const launch = () => createProblems({ queue: slot('queue'), run: slot('run'), token: () => state.token, now: () => state.now,
    phone: () => ({ app: 'android', version: '1.1.0 (5)', device: 'Android 15' }),
    post: async (body, t) => { if (state.up) posts.push({ body: JSON.parse(body), token: t }); return state.up; } });
  return { launch, posts, state, files };
}

test('an error shown is sent once, with the app and the screen', async () => {
  const p = phone({ token: 't' }), app = p.launch();
  assert.equal(kindOf(ADRIEN), 'ecran');
  app.tell({ kind: 'ecran', message: ADRIEN, screen: '/app/strava', brand: 'strava' });
  app.tell({ kind: 'ecran', message: ADRIEN, screen: '/app/strava', brand: 'strava' });
  await app.send(); await app.send();
  assert.equal(p.posts.length, 1);
  assert.deepEqual({ ...p.posts[0].body, at: '' }, { kind: 'ecran', message: ADRIEN, screen: '/app/strava', brand: 'strava', stack: '',
    at: '', app: 'android', version: '1.1.0 (5)', device: 'Android 15' });
});

test('without a network it waits on the phone, even through a restart', async () => {
  const p = phone({ token: 't', up: false }), app = p.launch();
  app.tell({ kind: 'ecran', message: ADRIEN }); await app.send();
  assert.equal(p.posts.length, 0);
  p.state.up = true; await p.launch().send();
  assert.equal(p.posts.length, 1);
  assert.equal(p.files.queue, undefined);
});

test('a phone never paired goes through its page, or without a name after a while', async () => {
  const p = phone(), app = p.launch(), page: string[] = [];
  app.tell({ kind: 'ecran', message: ADRIEN }); await app.send();
  assert.equal(p.posts.length, 0, 'a page is coming');
  await app.send(body => page.push(body));
  assert.equal(page.length, 1);
  app.tell({ kind: 'ecran', message: 'Autre' }); p.state.now += 11 * 60000; await app.send();
  assert.equal(p.posts[0].token, null);
});

test('closed while on screen: told at the next launch; put away first: nothing', async () => {
  const p = phone({ token: 't' });
  p.launch().onScreen(true);
  const next = p.launch(); next.onScreen(true); await next.send();
  assert.equal(p.posts[0].body.kind, 'plantage');
  next.onScreen(false); next.onScreen(true); next.onScreen(false);
  const after = p.launch(); after.onScreen(true); await after.send();
  assert.equal(p.posts.length, 1);
});

test('a fatal script error is told once, with its place', async () => {
  const p = phone({ token: 't' }), app = p.launch();
  app.onScreen(true); app.crashed(new TypeError('x is not a function'), true);
  const next = p.launch(); next.onScreen(true); await next.send();
  assert.equal(p.posts.length, 1);
  assert.match(p.posts[0].body.message, /^TypeError/);
  assert.ok(p.posts[0].body.stack);
});

test('a deploy is not an alert, a consent not given is not a problem', () => {
  assert.equal(kindOf('PaceForge ne répond pas pour le moment (502). Réessaie dans quelques instants.'), 'reseau');
  assert.equal(kindOf('PaceForge ne répond pas pour le moment (403). Réessaie dans quelques instants.'), 'ecran');
  assert.equal(kindOf('Accepte le suivi de tes données de santé dans PaceForge pour envoyer tes mesures.'), '');
});

test('a phone without Health Connect is not a problem of the app', () => {
  assert.equal(kindOf(HEALTH_MISSING), '');
  assert.equal(kindOf(HEALTH_UNSUPPORTED), '');
});

test('a full disk never fails the app', () => {
  const broken = { read: () => { throw new Error('disk'); }, write: () => { throw new Error('disk'); }, clear: () => { throw new Error('disk'); } };
  const app = createProblems({ queue: broken, run: broken, token: () => null, post: async () => true, phone: () => ({ app: 'iphone', version: '', device: '' }) });
  app.tell({ kind: 'ecran', message: 'x' }); app.onScreen(true); app.onScreen(false); app.crashed('x', true);
});
