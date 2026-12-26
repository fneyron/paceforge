import { Platform } from 'react-native';
import * as Application from 'expo-application';
import { File, Paths } from 'expo-file-system';
import * as Updates from 'expo-updates';
import { ORIGIN } from './api';
import { createProblems, Phone } from './problems';
import { KEYS, readNow } from './secure';

// Files, not the keychain: written at once, while the app is closing.
const slot = (name: string) => {
  const file = () => new File(Paths.document, name);
  return { read: () => { const f = file(); return f.exists ? f.textSync() : null; }, write: (text: string) => file().write(text),
    clear: () => { const f = file(); if (f.exists) f.delete(); } };
};
const version = () => `${Application.nativeApplicationVersion || '?'} (${Application.nativeBuildVersion || '?'})`;
/** After the browser's own name: the server knows which app and version a page is shown in. */
export const userAgent = () => `PaceForge/${version()}`;
/** The installed version and, when it runs a correction received since (docs/mises-a-jour-app.md), when that one was made. */
const running = () => version() + (Updates.createdAt && !Updates.isEmbeddedLaunch ? ` + ${Updates.createdAt.toISOString().slice(5, 16)}` : '');
const phone = (): Phone => {
  const c = Platform.constants as { Release?: string; Model?: string };
  return Platform.OS === 'ios' ? { app: 'iphone', version: running(), device: `iOS ${Platform.Version}` }
    : { app: 'android', version: running(), device: [`Android ${c?.Release || Platform.Version}`, c?.Model].filter(Boolean).join(' · ').slice(0, 60) };
};
export const problems = createProblems({
  queue: slot('paceforge-problems.json'), run: slot('paceforge-run'), phone,
  token: () => { try { return JSON.parse(readNow(KEYS.pair) || 'null')?.token || null; } catch { return null; } },
  // any answer but a server's failure takes the report: it is never sent for ever
  post: async (body, token) => {
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(`${ORIGIN}/api/problems`, { method: 'POST', body, signal: controller.signal,
        headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) } });
      return response.status < 500;
    } catch { return false; } finally { clearTimeout(timer); }
  },
});
/** Through the page shown, in its session: a phone never paired has no token of its own. */
export const pagePost = (body: string) => `fetch('/api/problems', { method: 'POST', credentials: 'same-origin', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: ${JSON.stringify(body)} }).catch(function () {}); true;`;

type Handler = (error: unknown, fatal?: boolean) => void;
const utils = (globalThis as { ErrorUtils?: { getGlobalHandler(): Handler; setGlobalHandler(handler: Handler): void } }).ErrorUtils;
if (utils) {
  const before = utils.getGlobalHandler();
  utils.setGlobalHandler((error, fatal) => { problems.crashed(error, !!fatal); before(error, fatal); });
}
