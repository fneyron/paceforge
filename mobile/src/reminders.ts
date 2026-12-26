import { ORIGIN } from './api';

// Coaching's local reminders (owner, 2026-12-20: « Notifications iPhone : la séance du jour le matin, et « c'était
// comment ? » après une sortie »). Since « Met les notification des appli quand une séance est détecté » (same day),
// « C'était comment ? » comes by push from the server as soon as the run is detected (app/services/push_ressenti);
// the fixed evening one stays only for a phone without a push token (permission refused, an older build). Since
// « Notification du matin à jour » (owner, 2026-12-21), « Séance du jour » comes by push too, at 7:30, as the plan
// reads it that morning (app/services/push_matin: lightened, moved or regenerated since the app was last opened); a
// phone with a push token schedules nothing itself, and the token is handed over with « matin » so that the server
// knows this build no longer does. Pure: the page hands the week's sessions over (static/js/app.js, GET
// /coaching/rappels), this file turns them into notifications at fixed local times, reminders-native.ts schedules them
// with expo-notifications, App.tsx wires both. Without push the local text is the session as the plan held it when the
// app was last opened; nothing about health; the tap opens Coaching at that day where the session reads as it is now.

export const MORNING = { hour: 7, minute: 30 }; // « Séance du jour » (choix pratique: before most morning runs leave)
export const EVENING = { hour: 20, minute: 30 }; // « C'était comment ? » (choix pratique: after most evening runs)
export const MAX_DAYS = 7; // the server sends a week; never more is scheduled (iOS keeps 64 pending at most)
export const PREFIX = 'pf-coaching-';

export type Session = { day: string; name: string; href: string; done: boolean; felt: boolean };
export type Reminder = { id: string; at: Date; title: string; body: string; url: string };

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const HREF = /^\/coaching\?d=\d{4}-\d{2}-\d{2}(#[a-z-]+)?$/;

/** The sessions of a `coaching-reminders` message, kept only when every field is what the server sends. */
export function readSessions(raw: unknown): Session[] | null {
  const m = raw as { type?: unknown; v?: unknown; sessions?: unknown } | null;
  if (m?.type !== 'coaching-reminders' || m.v !== 1 || !Array.isArray(m.sessions)) return null;
  const out: Session[] = [];
  for (const s of m.sessions.slice(0, MAX_DAYS)) {
    const x = s as Partial<Session> | null;
    if (!x || typeof x.day !== 'string' || !DAY.test(x.day) || typeof x.name !== 'string' || !x.name.trim() ||
        x.name.length > 80 || typeof x.href !== 'string' || !HREF.test(x.href) || typeof x.done !== 'boolean' ||
        typeof x.felt !== 'boolean') return null;
    out.push({ day: x.day, name: x.name.trim(), href: x.href, done: x.done, felt: x.felt });
  }
  return out;
}

/** Réglages › Notifications: the hour of « Séance du jour » the athlete chose, as the server says it; else 7:30. */
export function readMorning(raw: unknown): { hour: number; minute: number } {
  const at = (raw as { at?: unknown } | null)?.at;
  const m = typeof at === 'string' ? /^([01]\d|2[0-3]):([0-5]\d)$/.exec(at) : null;
  return m ? { hour: Number(m[1]), minute: Number(m[2]) } : MORNING;
}

function at(day: string, time: { hour: number; minute: number }): Date {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y, m - 1, d, time.hour, time.minute, 0, 0); // the phone's local time
}

/** The notifications to schedule from now on: each planned day's morning (not once done), and its evening question
 * (not once the ressenti is given). Never with `push`: the server sends both, the morning as the plan reads it that
 * day and the question right after the run. Past moments are left out. */
export function plan(sessions: Session[], now: Date, push = false, hour = MORNING): Reminder[] {
  const out: Reminder[] = [];
  if (push) return out;
  for (const s of sessions) {
    const morning = at(s.day, hour), evening = at(s.day, EVENING);
    if (!s.done && morning > now) {
      out.push({ id: `${PREFIX}${s.day}-matin`, at: morning, title: 'Séance du jour', body: s.name, url: ORIGIN + s.href });
    }
    if (!s.felt && evening > now) {
      out.push({ id: `${PREFIX}${s.day}-soir`, at: evening, title: 'C’était comment ?',
        body: `${s.name} : dis comment tu l’as sentie, en un toucher.`, url: `${ORIGIN}${s.href.split('#')[0]}#ressenti` });
    }
  }
  return out.sort((a, b) => a.at.getTime() - b.at.getTime());
}

/** The page a tapped reminder opens: PaceForge's own Coaching only (a bare path, as the server's pushes sent before
 * 21 Dec 2026, is read on PaceForge). */
export function openedUrl(data: unknown): string | null {
  const url = (data as { url?: unknown } | null)?.url;
  if (typeof url !== 'string') return null;
  try {
    const u = new URL(url, ORIGIN);
    return u.origin === ORIGIN && u.pathname === '/coaching' ? u.toString() : null;
  } catch { return null; }
}

const PUSH_TOKEN = /^Expo(nent)?PushToken\[[A-Za-z0-9_-]{10,120}\]$/;

/** The script that hands the phone's push token to the page (static/js/app.js › window.paceforgePush), or null;
 * « matin »: this build takes « Séance du jour » by push too (app/services/push_matin); « appel »: it holds the
 * coach's ringtone and its Android channel (reminders-native), so « Ton coach t'appelle » may name them. */
export function pushScript(token: unknown, platform: string): string | null {
  if (typeof token !== 'string' || !PUSH_TOKEN.test(token)) return null;
  return `window.paceforgePush && window.paceforgePush(${JSON.stringify(token)}, ${JSON.stringify(platform === 'android' ? 'android' : 'ios')}, "matin", "appel"); true;`;
}

/** Réglages › Notifications in the app: the page asks whether the phone lets them through (« etat ») or has them turned
 * on (« activer »); from this site's Réglages only. */
export function notificationsAsked(pageUrl: string, data: unknown): 'etat' | 'activer' | null {
  const d = data as { type?: unknown; action?: unknown } | null;
  if (d?.type !== 'notifications' || (d.action !== 'etat' && d.action !== 'activer')) return null;
  try {
    const u = new URL(pageUrl);
    return u.origin === ORIGIN && u.pathname === '/settings' ? d.action : null;
  } catch { return null; }
}

export type Access = 'granted' | 'denied' | 'undetermined';
export function accessScript(state: Access): string {
  return `window.paceforgeNotifications && window.paceforgeNotifications(${JSON.stringify(state)}); true;`;
}
