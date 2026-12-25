// Corrections of the app that reach a phone without the store (docs/mises-a-jour-app.md; owner, 25 Dec 2026: « du coup il
// doivent constament mettre à jour ?? »). A launch already looks for one (app.json `updates`), used at the launch after;
// a phone keeps an app alive for days, so it is also looked for on screen, and used when the app comes back after a
// while: as if it had been opened again, never under the athlete's fingers.
export const LOOK_MS = 15 * 60000, AWAY_MS = 10 * 60000, SETTLE_MS = 400;

type Deps = { look: () => Promise<boolean>; restart: () => Promise<void>; idle: () => boolean; now?: () => number;
  wait?: (ms: number) => Promise<void> };

/** `look`: asks and downloads, true when a correction is ready. `idle`: nothing under way that a restart would lose. */
export function createUpdates({ look, restart, idle, now = Date.now, wait = ms => new Promise(done => setTimeout(done, ms)) }: Deps) {
  let ready = false, looking = false, looked = -Infinity, left: number | null = null, visible = false;
  async function find() {
    if (ready || looking || now() - looked < LOOK_MS) return;
    looking = true; looked = now();
    try { ready = await look(); } catch { /* no network: asked again later */ } finally { looking = false; }
  }
  return async (state: string) => {
    if (state === 'background') { visible = false; left ??= now(); return; }
    if (state !== 'active') return;
    const away = left === null ? 0 : now() - left;
    visible = true; left = null;
    if (ready && away >= AWAY_MS) {
      await wait(SETTLE_MS);  // a notification or a link that brought the app back is told just after
      if (visible && idle()) {
        ready = false;
        try { await restart(); return; } catch { /* the next launch takes it */ }
      }
    }
    await find();
  };
}
