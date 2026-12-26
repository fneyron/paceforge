// The part of the app that only an installed version can change (native modules, permissions, plugins, icons), as one
// fingerprint per platform, kept in native-version.json. It is the app's runtimeVersion (app.config.js): an update sent
// over the air (docs/mises-a-jour-app.md) reaches only the versions with the same native part.
//   node scripts/native-version.mjs           fails when native-version.json is out of date (CI)
//   node scripts/native-version.mjs --write   writes it: this change asks people for a new version of the app
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import fingerprint from '@expo/fingerprint';

const { createFingerprintAsync, SourceSkips } = fingerprint;
const root = fileURLToPath(new URL('..', import.meta.url)), file = root + 'native-version.json';
// Without Firebase's file, which only the store build has, nor modules from elsewhere: the same answer everywhere.
delete process.env.NODE_PATH;
delete process.env.GOOGLE_SERVICES_JSON;
const sourceSkips = SourceSkips.ExpoConfigVersions |
  SourceSkips.PackageJsonScriptsAll | SourceSkips.GitIgnore | SourceSkips.ExpoConfigEASProject;

const now = {};
for (const platform of ['ios', 'android']) {
  process.env.PF_NATIVE_VERSION = platform;
  // the widget's Swift is generated into the iPhone project, the fingerprint does not know it
  const extraSources = platform === 'ios' ? [{ type: 'dir', filePath: 'targets', reasons: ['widget'] }] : [];
  const { hash, sources } = await createFingerprintAsync(root, { platforms: [platform], sourceSkips, extraSources, ignorePaths: ['eas.json'], silent: true });
  // it only prints when the configuration cannot be read, and gives a fingerprint that would miss every permission
  for (const id of ['expoConfig', `expoAutolinkingConfig:${platform}`, `rncoreAutolinkingConfig:${platform}`]) {
    if (!sources.some(source => source.id === id)) throw new Error(`${id} could not be read.`);
  }
  now[platform] = hash.slice(0, 16);
}
const kept = (() => { try { return JSON.parse(readFileSync(file, 'utf8')); } catch { return {}; } })();
const changed = Object.keys(now).filter(platform => now[platform] !== kept[platform]);
if (process.argv.includes('--write')) {
  writeFileSync(file, JSON.stringify(now, null, 2) + '\n');
  console.log(changed.length ? `New native part: ${changed.join(', ')}. People will have to install a new version.` : 'Same native part.');
} else if (changed.length) {
  console.error(`::error::The native part of the app changed (${changed.join(', ')}). If that is wanted, run « node scripts/native-version.mjs --write » in mobile/ and commit native-version.json: people will have to install a new version of the app. Otherwise undo what changed it.`);
  process.exit(1);
} else console.log(`Native part unchanged: iOS ${now.ios}, Android ${now.android}.`);
