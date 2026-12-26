import { test } from 'node:test';
import assert from 'node:assert/strict';
import { notificationsAsked, openedUrl, plan, pushScript, readMorning, readSessions, Session } from './reminders';

process.env.TZ = process.env.TZ || 'Europe/Paris';
const s = (day: string, more: Partial<Session> = {}): Session =>
  ({ day, name: 'Footing 45 min', href: `/coaching?d=${day}`, done: false, felt: false, ...more });

test('only a well-formed message from the server is read', () => {
  const ok = { type: 'coaching-reminders', v: 1, sessions: [s('2026-12-21')] };
  assert.deepEqual(readSessions(ok), [s('2026-12-21')]);
  assert.equal(readSessions({ ...ok, v: 2 }), null);
  assert.equal(readSessions({ ...ok, sessions: [{ ...s('2026-12-21'), href: 'https://evil.test/' }] }), null);
  assert.equal(readSessions({ ...ok, sessions: [{ ...s('2026-12-21'), day: '21/12' }] }), null);
  assert.deepEqual(readSessions({ ...ok, sessions: [] }), [], 'no plan: nothing to schedule, the old ones go');
  assert.equal(readSessions({ type: 'other' }), null);
});

test('a morning and an evening per planned day, past moments left out', () => {
  const now = new Date(2026, 11, 21, 9, 0); // Monday 9:00 local
  const out = plan([s('2026-12-21'), s('2026-12-23', { name: 'Séance 1h05' })], now);
  assert.deepEqual(out.map(r => r.id), ['pf-coaching-2026-12-21-soir', 'pf-coaching-2026-12-23-matin', 'pf-coaching-2026-12-23-soir']);
  assert.equal(out[1].at.getHours(), 7);
  assert.equal(out[1].at.getMinutes(), 30);
  assert.equal(out[1].body, 'Séance 1h05');
  assert.equal(out[0].url, 'https://paceforge.fr/coaching?d=2026-12-21#ressenti');
  assert.equal(out[1].url, 'https://paceforge.fr/coaching?d=2026-12-23');
});

test('done: no morning; ressenti given: no evening', () => {
  const now = new Date(2026, 11, 21, 6, 0);
  assert.deepEqual(plan([s('2026-12-21', { done: true })], now).map(r => r.id), ['pf-coaching-2026-12-21-soir']);
  assert.deepEqual(plan([s('2026-12-21', { done: true, felt: true })], now), []);
});

test('the hour of the morning chosen in Réglages', () => {
  assert.deepEqual(readMorning({ at: '06:00' }), { hour: 6, minute: 0 });
  for (const at of [undefined, null, '6h', '25:00']) assert.deepEqual(readMorning({ at }), { hour: 7, minute: 30 });
  const out = plan([s('2026-12-21')], new Date(2026, 11, 21, 5, 0), false, { hour: 6, minute: 0 });
  assert.equal(out[0].at.getHours(), 6);
  assert.equal(out[1].at.getHours(), 20, 'the evening question keeps its hour');
});

test('only Réglages asks about the phone’s notifications', () => {
  assert.equal(notificationsAsked('https://paceforge.fr/settings?app_nav=1', { type: 'notifications', action: 'etat' }), 'etat');
  assert.equal(notificationsAsked('https://paceforge.fr/settings', { type: 'notifications', action: 'activer' }), 'activer');
  assert.equal(notificationsAsked('https://paceforge.fr/settings', { type: 'notifications', action: 'autre' }), null);
  assert.equal(notificationsAsked('https://paceforge.fr/coaching', { type: 'notifications', action: 'etat' }), null);
  assert.equal(notificationsAsked('https://evil.test/settings', { type: 'notifications', action: 'etat' }), null);
});

test('a tapped reminder opens PaceForge Coaching only', () => {
  assert.equal(openedUrl({ url: 'https://paceforge.fr/coaching?d=2026-12-21#ressenti' }), 'https://paceforge.fr/coaching?d=2026-12-21#ressenti');
  assert.equal(openedUrl({ url: 'https://paceforge.fr/settings' }), null);
  // any other page of the site goes through Coaching (app/services/push_ressenti.link)
  assert.equal(openedUrl({ url: 'https://paceforge.fr/coaching?ouvrir=%2Factivity%2F4%23ressenti' }), 'https://paceforge.fr/coaching?ouvrir=%2Factivity%2F4%23ressenti');
  assert.equal(openedUrl({ url: 'https://evil.test/coaching' }), null);
  assert.equal(openedUrl(null), null);
  // the server's pushes sent a bare path until 21 Dec 2026: read on PaceForge
  assert.equal(openedUrl({ url: 'https://paceforge.fr/coaching?d=2026-12-21#seance-du-jour' }), 'https://paceforge.fr/coaching?d=2026-12-21#seance-du-jour');
  assert.equal(openedUrl({ url: '/coaching?d=2026-12-21#ressenti' }), 'https://paceforge.fr/coaching?d=2026-12-21#ressenti');
  assert.equal(openedUrl({ url: '//evil.test/coaching' }), null);
});

test('with a push token, nothing scheduled on the phone: the server sends the morning and the question', () => {
  const now = new Date(2026, 11, 20, 6, 0);
  const s = [{ day: '2026-12-20', name: 'Footing 45 min', href: '/coaching?d=2026-12-20', done: false, felt: false }];
  assert.deepEqual(plan(s, now).map(r => r.id), ['pf-coaching-2026-12-20-matin', 'pf-coaching-2026-12-20-soir']);
  assert.deepEqual(plan(s, now, true), []);
});

test('the push token handed to the page, only a valid one', () => {
  assert.equal(pushScript('ExponentPushToken[abcdefghij123]', 'ios'),
    'window.paceforgePush && window.paceforgePush("ExponentPushToken[abcdefghij123]", "ios", "matin", "appel"); true;');
  assert.equal(pushScript('ExponentPushToken[x"]);alert(1)//]', 'ios'), null);
  assert.equal(pushScript(null, 'ios'), null);
});
