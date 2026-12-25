import assert from 'node:assert/strict';
import { generateKeyPairSync, verify } from 'node:crypto';
import { test } from 'node:test';

import { appleToken, distribute } from './testflight-distribute.mjs';

/** Apple, as far as the script sees it: `states` are what each look at the build finds. */
function apple(states) {
  const posts = [];
  let look = 0;
  let submitted = false;
  const now = () => states[Math.min(look, states.length - 1)];
  const api = async (method, path, body) => {
    if (method === 'POST') {
      posts.push([path, body]);
      if (path.endsWith('Submissions')) submitted = true;
      return null;
    }
    if (path.startsWith('/v1/betaGroups')) {
      return { data: [{ id: 'g0', attributes: { name: 'Autres' } }, { id: 'g1', attributes: { name: 'Proches' } }] };
    }
    if (path.startsWith('/v1/builds?')) {
      const [processing] = now();
      if (processing instanceof Error) { look += 1; throw processing; }
      if (processing !== 'VALID') look += 1;
      return { data: processing ? [{ id: 'b1', attributes: { processingState: processing } }] : [] };
    }
    const external = now()[1];
    if (external === 'PROCESSING') look += 1;
    return { data: { attributes: { externalBuildState: submitted ? 'IN_BETA_TESTING' : external } } };
  };
  return { api, posts };
}
const options = { appId: '1', build: '54', group: 'Proches', wait: async () => {}, log: () => {} };

test('a new build waits for Apple, joins the group and goes to review', async () => {
  const down = Object.assign(new Error('Apple: 503'), { status: 503 });
  const { api, posts } = apple([[null], ['PROCESSING'], [down], ['VALID', 'PROCESSING'], ['VALID', 'READY_FOR_BETA_SUBMISSION']]);
  assert.equal(await distribute(api, options), 'IN_BETA_TESTING');
  assert.deepEqual(posts.map(([path]) => path), ['/v1/betaGroups/g1/relationships/builds', '/v1/betaAppReviewSubmissions']);
  assert.deepEqual(posts[0][1], { data: [{ type: 'builds', id: 'b1' }] });
});

test('a build already with the testers is not submitted again', async () => {
  const { api, posts } = apple([['VALID', 'IN_BETA_TESTING']]);
  assert.equal(await distribute(api, options), 'IN_BETA_TESTING');
  assert.equal(posts.length, 1);
});

test('a refused build, a missing answer or an unknown group stops with an error', async () => {
  await assert.rejects(distribute(apple([['INVALID']]).api, options), /INVALID/);
  await assert.rejects(distribute(apple([['VALID', 'MISSING_EXPORT_COMPLIANCE']]).api, options), /MISSING_EXPORT_COMPLIANCE/);
  await assert.rejects(distribute(apple([['VALID', 'IN_BETA_TESTING']]).api, { ...options, group: 'X' }), /No external/);
  const denied = Object.assign(new Error('Apple: 403'), { status: 403 });
  await assert.rejects(distribute(apple([[denied]]).api, options), /403/);
  await assert.rejects(distribute(apple([['PROCESSING']]).api, options), /still not processed/);
});

test('the Apple token is a signed ES256 one', () => {
  const { privateKey, publicKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
  const keyP8 = privateKey.export({ type: 'pkcs8', format: 'pem' });
  const [head, body, signature] = appleToken({ issuerIdentifier: 'i', keyIdentifier: 'k', keyP8 }, 1000_000).split('.');
  assert.deepEqual(JSON.parse(Buffer.from(body, 'base64url')), { iss: 'i', iat: 1000, exp: 1600, aud: 'appstoreconnect-v1' });
  assert.ok(verify('sha256', Buffer.from(`${head}.${body}`), { key: publicKey, dsaEncoding: 'ieee-p1363' }, Buffer.from(signature, 'base64url')));
});
