// Gives a build already sent to TestFlight to an external test group.
//   EXPO_TOKEN=… node scripts/testflight-distribute.mjs <build number> <group name>
// Apple gives new builds to internal testers only: an external group receives the builds
// added to it, once submitted for beta review. `eas submit --groups` takes internal groups only.
// The App Store Connect key is the one EAS already submits this app with. It stays in memory:
// never print it, nor a whole response that could hold it.
import { createPrivateKey, sign } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const ASC = 'https://api.appstoreconnect.apple.com';
const TRIES = 60; // one a minute: Apple usually needs 5 to 10 minutes
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function expo(token, query, variables) {
  const response = await fetch('https://api.expo.dev/graphql', {
    method: 'POST',
    headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' },
    body: JSON.stringify({ query, variables }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok || body.errors || !body.data) {
    throw new Error(`Expo: ${response.status} ${body.errors?.[0]?.message ?? 'no data'}`);
  }
  return body.data;
}

/** The key of `eas submit` for this app (same queries as eas-cli 24.12.1). */
async function submissionKey(token, { owner, slug, bundleIdentifier }) {
  const { account } = await expo(token, `query ($owner: String!, $bundle: String!) {
    account { byName(accountName: $owner) { id appleAppIdentifiers(bundleIdentifier: $bundle) { id } } }
  }`, { owner, bundle: bundleIdentifier });
  const identifier = account.byName.appleAppIdentifiers[0]?.id;
  if (!identifier) throw new Error(`Expo does not know ${bundleIdentifier}.`);
  const { app } = await expo(token, `query ($name: String!, $identifier: String!) {
    app { byFullName(fullName: $name) { id
      iosAppCredentials(filter: { appleAppIdentifierId: $identifier }) { id appStoreConnectApiKeyForSubmissions { id } }
    } }
  }`, { name: `@${owner}/${slug}`, identifier });
  const id = app.byFullName.iosAppCredentials[0]?.appStoreConnectApiKeyForSubmissions?.id;
  if (!id) throw new Error('No App Store Connect key for submissions in EAS.');
  const { appStoreConnectApiKey } = await expo(token, `query ($id: ID!) {
    appStoreConnectApiKey { byId(id: $id) { id issuerIdentifier keyIdentifier keyP8 } }
  }`, { id });
  return appStoreConnectApiKey.byId;
}

export function appleToken({ issuerIdentifier, keyIdentifier, keyP8 }, now = Date.now()) {
  const part = (value) => Buffer.from(JSON.stringify(value)).toString('base64url');
  const iat = Math.floor(now / 1000);
  // a key without an issuer is an individual one: Apple wants `sub: user` instead
  const who = issuerIdentifier ? { iss: issuerIdentifier } : { sub: 'user' };
  const head = part({ alg: 'ES256', kid: keyIdentifier, typ: 'JWT' });
  const text = `${head}.${part({ ...who, iat, exp: iat + 600, aud: 'appstoreconnect-v1' })}`;
  const signature = sign('sha256', Buffer.from(text), { key: createPrivateKey(keyP8), dsaEncoding: 'ieee-p1363' });
  return `${text}.${signature.toString('base64url')}`;
}

export function appleApi(key) {
  return async (method, path, body) => {
    const response = await fetch(ASC + path, {
      method,
      headers: { authorization: `Bearer ${appleToken(key)}`, 'content-type': 'application/json' },
      body: body && JSON.stringify(body),
    });
    const text = await response.text();
    if (!response.ok) {
      let detail = '';
      try { detail = JSON.parse(text).errors.map((e) => `${e.code}: ${e.detail}`).join(' ; '); } catch { /* not JSON */ }
      const error = new Error(`Apple: ${method} ${path.split('?')[0]} ${response.status} ${detail}`);
      error.status = response.status;
      throw error;
    }
    return text ? JSON.parse(text) : null;
  };
}

/** Waits for Apple to process the build, adds it to the group, submits it for beta review. */
export async function distribute(api, { appId, build, group, wait = () => pause(60_000), log = console.log }) {
  const groups = await api('GET', `/v1/betaGroups?filter[app]=${appId}&filter[isInternalGroup]=false&limit=200`);
  const target = groups.data.find((g) => g.attributes.name === group);
  if (!target) throw new Error(`No external TestFlight group named ${group}.`);

  const find = async () => {
    const found = await api('GET', `/v1/builds?filter[app]=${appId}&filter[version]=${build}`
      + '&filter[preReleaseVersion.platform]=IOS&sort=-uploadedDate&limit=1');
    const one = found.data[0];
    if (!one || one.attributes.processingState === 'PROCESSING') return null;
    if (one.attributes.processingState !== 'VALID') {
      throw new Error(`Apple refused build ${build}: ${one.attributes.processingState}.`);
    }
    const { data } = await api('GET', `/v1/builds/${one.id}/buildBetaDetail`);
    const state = data.attributes.externalBuildState;
    return state === 'PROCESSING' ? null : { id: one.id, state };
  };
  let ready = null;
  for (let i = 0; i < TRIES && !ready; i += 1) {
    if (i) await wait();
    try {
      ready = await find();
    } catch (error) {
      // a passing failure at Apple or on the network is one more minute; a refusal is final
      if (error.status ? error.status < 500 && error.status !== 429 : !(error instanceof TypeError)) throw error;
      log(error.message);
    }
    if (!ready) log(`Build ${build}: Apple is still processing it.`);
  }
  if (!ready) throw new Error(`Build ${build} is still not processed after ${TRIES} minutes.`);

  // adding a build the group already has changes nothing
  await api('POST', `/v1/betaGroups/${target.id}/relationships/builds`, { data: [{ type: 'builds', id: ready.id }] });
  if (ready.state === 'READY_FOR_BETA_SUBMISSION') {
    await api('POST', '/v1/betaAppReviewSubmissions', {
      data: { type: 'betaAppReviewSubmissions', relationships: { build: { data: { type: 'builds', id: ready.id } } } },
    });
  } else if (!['WAITING_FOR_BETA_REVIEW', 'IN_BETA_REVIEW', 'BETA_APPROVED', 'READY_FOR_BETA_TESTING', 'IN_BETA_TESTING'].includes(ready.state)) {
    throw new Error(`Build ${build} cannot go to external testers: ${ready.state}.`);
  }
  const { data } = await api('GET', `/v1/builds/${ready.id}/buildBetaDetail`);
  return data.attributes.externalBuildState;
}

async function main() {
  const [build, group] = process.argv.slice(2);
  if (!/^\d+(\.\d+)*$/.test(build ?? '') || !group) throw new Error('Usage: testflight-distribute.mjs <build number> <group name>');
  if (!process.env.EXPO_TOKEN) throw new Error('EXPO_TOKEN is missing.');
  const read = (name) => JSON.parse(readFileSync(new URL(`../${name}`, import.meta.url), 'utf8'));
  const { owner, slug, ios } = read('app.json').expo;
  const appId = read('eas.json').submit.production.ios.ascAppId;
  const key = await submissionKey(process.env.EXPO_TOKEN, { owner, slug, bundleIdentifier: ios.bundleIdentifier });
  const state = await distribute(appleApi(key), { appId, build, group });
  console.log(`Build ${build} → ${group}: ${state}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.log(`::error::${error.message}`);
    process.exitCode = 1;
  });
}
