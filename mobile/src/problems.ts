// What goes wrong in the app is told by itself (docs/problemes.md; owner, 25 Dec 2026: « Il faut remonter automatiquement
// les erreurs », « Ça ne devrait pas rester inaperçu »): every error message shown, a script that fails, the app closed
// while it was on screen. Kept on the phone until the server takes it. Never a measurement: these are the app's own
// sentences, and the server drops figures and quoted text (app/services/problems.py).
import type { Provider } from './connections';
import { HEALTH_MISSING, HEALTH_UNSUPPORTED } from './health-read';

export type Kind = 'plantage' | 'ecran' | 'script' | 'reseau' | 'connexion';
export type Told = { kind: Kind; message: string; stack?: string; screen?: string; brand?: Provider | '' };
export type Problem = Told & { at: string; app: 'android' | 'iphone'; version: string; device: string };
type Slot = { read(): string | null; write(text: string): void; clear(): void };
export type Phone = { app: 'android' | 'iphone'; version: string; device: string };
type Deps = { queue: Slot; run: Slot; phone: () => Phone; token: () => string | null;
  post: (body: string, token: string | null) => Promise<boolean>; now?: () => number };

const MAX = 20, AGAIN_MS = 10 * 60000, ALONE_MS = 10 * 60000;

/** A sentence that only says the network or a deploy is in the way: listed, never an alert. '' : not a problem. */
export function kindOf(message: string): Kind | '' {
  if (/^Accepte le suivi/.test(message)) return '';  // a choice the athlete has not made, said in red
  if ([HEALTH_MISSING, HEALTH_UNSUPPORTED].includes(message)) return '';  // not on this phone: the screen offers to install it
  if (/^Cet écran nécessite une connexion/.test(message)) return '';  // told with its cause where the page failed
  return /\(50[234]\)|^Connexion interrompue|^Network request failed/.test(message) ? 'reseau' : 'ecran';
}

export function createProblems(deps: Deps) {
  const now = deps.now ?? Date.now;
  const told = new Map<string, number>();
  let sending = false, started = false;
  const load = (): Problem[] => {
    try { const list = JSON.parse(deps.queue.read() || '[]'); return Array.isArray(list) ? list : []; } catch { return []; }
  };
  const save = (list: Problem[]) => { try { if (list.length) deps.queue.write(JSON.stringify(list)); else deps.queue.clear(); } catch { /* no room */ } };

  function tell(problem: Told, at = now()) {
    try {
      const key = [problem.kind, problem.message, problem.brand].join('|');
      if (at - (told.get(key) ?? -Infinity) < AGAIN_MS) return;
      told.set(key, at);
      save([...load(), { ...problem, message: problem.message.slice(0, 2000), stack: (problem.stack || '').slice(0, 6000),
        at: new Date(at).toISOString(), ...deps.phone() }].slice(-MAX));
    } catch { /* telling never fails the app */ }
  }
  /** The phone's token, else the page's own session (`page`: it posts what it is given), names the account. Without
   * either, what is recent waits for one; the rest goes without a name. */
  async function send(page?: (body: string) => void) {
    if (sending) return;
    sending = true;
    try {
      for (let list = load(); list.length; list = load()) {
        const first = list[0], body = JSON.stringify(first), token = deps.token();
        if (token || !page) {
          if (!token && now() - Date.parse(first.at) < ALONE_MS) return;
          if (!await deps.post(body, token)) return;
        } else page(body);
        save(load().filter(p => JSON.stringify(p) !== body));
      }
    } catch { /* again next time */ } finally { sending = false; }
  }
  /** On screen or put away. A launch that finds the last run still « on screen »: the app was closed by a failure
   * (put away or closed by hand, it leaves the screen first). */
  function onScreen(visible: boolean, screen = '') {
    try {
      if (visible && !started) {
        started = true;
        const last = deps.run.read();
        if (last !== null) {
          const [at, where] = last.split(' ');
          tell({ kind: 'plantage', message: 'L’app s’est fermée alors qu’elle était à l’écran', screen: where || '' }, Date.parse(at) || now());
        }
      }
      if (visible) deps.run.write(`${new Date(now()).toISOString()} ${screen}`);
      else deps.run.clear();
    } catch { /* no file: nothing to compare */ }
  }
  /** A script error, fatal: written before the app closes, sent at the next launch; not told twice. */
  function crashed(error: unknown, fatal: boolean) {
    const e = error instanceof Error ? error : new Error(String(error));
    tell({ kind: fatal ? 'plantage' : 'script', message: `${e.name}: ${e.message}`, stack: e.stack });
    if (fatal) try { deps.run.clear(); } catch { /* told twice then */ }
  }
  return { tell, send, onScreen, crashed };
}
