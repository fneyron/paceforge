import assert from 'node:assert/strict';
import test from 'node:test';
import { ORIGIN } from './api';
import { connectionLabel, erasedOnDisconnect, providerNames, readActionReply, readConnections, signInResult } from './connections';

test('connection status cannot come from a different origin, route, request or malformed payload', () => {
  const url = ORIGIN + '/mobile/connections';
  const payload = { type: 'connections', nonce: 'a'.repeat(64), user_id: 2, name: 'Florent',
    providers: { coros: 'connected', garmin: 'disconnected', strava: 'reconnect' } };
  assert.equal(readConnections(payload, url, payload.nonce)?.providers.coros, 'connected');
  for (const wrong of ['https://example.org/mobile/connections', ORIGIN + '/mobile/connections/extra', ORIGIN + '/settings']) {
    assert.equal(readConnections(payload, wrong, payload.nonce), null);
  }
  assert.equal(readConnections(payload, url, 'b'.repeat(64)), null);
  for (const data of [null, {}, { ...payload, type: 'session' }, { ...payload, user_id: '2' },
    { ...payload, providers: { coros: 'connected' } }, { ...payload, providers: { ...payload.providers, strava: 'yes' } }]) {
    assert.equal(readConnections(data, url, payload.nonce), null);
  }
  assert.equal(connectionLabel(), 'État à vérifier');
  assert.equal(connectionLabel('reconnect'), 'À reconnecter');
});

test('details, action answers and the sign-in outcome are read strictly', () => {
  const url = ORIGIN + '/mobile/connections', nonce = 'a'.repeat(64);
  const payload = { type: 'connections', nonce, user_id: 2, name: 'Florent',
    providers: { coros: 'connected', garmin: 'disconnected', strava: 'attention' },
    details: { coros: { last_sync: '2026-10-17T05:58:43+00:00', notice: null }, strava: { last_sync: 'hier', notice: 'Import incomplet' } } };
  const read = readConnections(payload, url, nonce)!;
  assert.deepEqual(read.details.coros, { lastSync: '2026-10-17T05:58:43+00:00', notice: null });
  assert.deepEqual(read.details.strava, { lastSync: null, notice: 'Import incomplet' });  // a date only
  assert.deepEqual(read.details.garmin, { lastSync: null, notice: null });  // an older server sends none
  const link = ORIGIN + '/mobile/oauth/coros#ticket';
  assert.deepEqual(readActionReply({ result: 'Synchronisation lancée.', link }, { provider: 'coros', kind: 'link' }),
    { result: 'Synchronisation lancée.', link });
  for (const wrong of ['https://example.org/mobile/oauth/coros#t', ORIGIN + '/mobile/oauth/strava#t', ORIGIN + '/settings']) {
    assert.equal(readActionReply({ link: wrong }, { provider: 'coros', kind: 'link' }).link, null);
  }
  assert.equal(readActionReply({ link }, { provider: 'coros', kind: 'sync' }).link, null);
  assert.equal(signInResult('paceforge://devices?connection=strava&result=ok', 'strava'), 'Strava connecté. Tes données arrivent.');
  // Garmin's app in full (its brand guidelines): « Garmin Connect », never « Garmin » alone, as the connection's name
  assert.equal(signInResult('paceforge://devices?connection=garmin&result=ok', 'garmin'), 'Garmin Connect connecté. Tes données arrivent.');
  assert.equal(providerNames.garmin, 'Garmin Connect');
  assert.equal(signInResult('paceforge://devices?connection=coros&result=cancelled', 'coros'), 'Connexion annulée.');
  assert.equal(signInResult('paceforge://devices?connection=coros&result=<b>', 'coros'), '');
  assert.equal(signInResult(null, 'coros'), '');
});

test('the official and closed connections are read from the server, none from an older one', () => {
  const url = ORIGIN + '/mobile/connections', nonce = 'a'.repeat(64);
  const payload = { type: 'connections', nonce, user_id: 2, name: 'Florent',
    providers: { coros: 'connected', garmin: 'disconnected', strava: 'connected' } };
  assert.deepEqual(readConnections(payload, url, nonce)?.closed, ['polar', 'oura', 'whoop', 'withings', 'wahoo']);  // not sent: closed
  assert.deepEqual(readConnections(payload, url, nonce)?.official, []);
  const closed = readConnections({ ...payload, closed: { garmin: true, other: true }, official: { coros: true, garmin: 'yes' },
    details: { garmin: { last_sync: null, notice: 'L’ancienne connexion Garmin est fermée.' } } }, url, nonce)!;
  assert.deepEqual(closed.closed, ['garmin', 'polar', 'oura', 'whoop', 'withings', 'wahoo']);
  assert.deepEqual(closed.official, ['coros']);
  assert.equal(closed.details.garmin.notice, 'L’ancienne connexion Garmin est fermée.');
});

test('Oura and WHOOP: shown only when the server sends them, closed when it does not or closes them', () => {
  const url = ORIGIN + '/mobile/connections', nonce = 'a'.repeat(64);
  const base = { type: 'connections', nonce, user_id: 2, name: 'Florent',
    providers: { coros: 'connected', garmin: 'disconnected', strava: 'connected' } };
  const older = readConnections(base, url, nonce)!;  // an older server, or both off
  assert.deepEqual([...older.closed].sort(), ['oura', 'polar', 'wahoo', 'whoop', 'withings']);
  assert.equal(older.providers.oura, 'disconnected');
  const on = readConnections({ ...base, providers: { ...base.providers, oura: 'connected', whoop: 'disconnected' },
    official: { oura: true, whoop: true }, details: { oura: { last_sync: null, notice: 'Déconnecter supprime tes données Oura de PaceForge.' } } }, url, nonce)!;
  assert.deepEqual(on.closed, ['polar', 'withings', 'wahoo']);  // not sent: closed
  assert.equal(on.providers.oura, 'connected');
  assert.deepEqual(on.official, ['oura', 'whoop']);
  assert.equal(on.details.oura.notice, 'Déconnecter supprime tes données Oura de PaceForge.');
  assert.equal(readConnections({ ...base, providers: { ...base.providers, oura: 'yes' } }, url, nonce), null);
  assert.deepEqual(readConnections({ ...base, providers: { ...base.providers, whoop: 'disconnected' }, closed: { whoop: true } }, url, nonce)!.closed.sort(), ['oura', 'polar', 'wahoo', 'whoop', 'withings']);
  assert.equal(providerNames.whoop, 'WHOOP');
  assert.equal(signInResult('paceforge://devices?connection=oura&result=ok', 'oura'), 'Oura connecté. Tes données arrivent.');
  const link = ORIGIN + '/mobile/oauth/whoop#ticket';
  assert.equal(readActionReply({ link }, { provider: 'whoop', kind: 'link' }).link, link);
});

test('Withings: its row only when the server sends it, its sheet like Oura\'s and WHOOP\'s', () => {
  const url = ORIGIN + '/mobile/connections', nonce = 'a'.repeat(64);
  const sent = readConnections({ type: 'connections', nonce, user_id: 2, name: 'Florent',
    providers: { coros: 'connected', garmin: 'disconnected', strava: 'connected', withings: 'disconnected' },
    official: { withings: true } }, url, nonce)!;
  assert.ok(!sent.closed.includes('withings'));
  assert.deepEqual(sent.official, ['withings']);
  assert.equal(providerNames.withings, 'Withings');
  assert.ok(!erasedOnDisconnect.includes('withings'), 'its data stays when it is disconnected');
  assert.equal(signInResult('paceforge://devices?connection=withings&result=ok', 'withings'), 'Withings connecté. Tes données arrivent.');
});

test('Polar: its row only when the server sends it, its data stays when it is disconnected', () => {
  const url = ORIGIN + '/mobile/connections', nonce = 'a'.repeat(64);
  const sent = readConnections({ type: 'connections', nonce, user_id: 2, name: 'Florent',
    providers: { coros: 'connected', garmin: 'disconnected', strava: 'connected', polar: 'connected' },
    official: { polar: true } }, url, nonce)!;
  assert.ok(!sent.closed.includes('polar'));
  assert.equal(sent.providers.polar, 'connected');
  assert.ok(!erasedOnDisconnect.includes('polar'));
});
