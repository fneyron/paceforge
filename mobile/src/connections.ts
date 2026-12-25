import { trusted } from './api';

export const providers = ['coros', 'garmin', 'polar', 'oura', 'whoop', 'withings', 'wahoo', 'strava'] as const;
export type Provider = typeof providers[number];
/** Oura and WHOOP (16 Dec. 2026): their official link only, sent by a server that offers them. An older server sends
 * neither: they are then « closed » (no row, no button). */
const optional: readonly Provider[] = ['polar', 'oura', 'whoop', 'withings', 'wahoo'];  // Withings (20 Dec. 2026), Polar (23 Dec.) and Wahoo (25 Dec.) likewise
/** The connections whose data PaceForge erases when they are disconnected: COROS's contract, Oura's §5(f), WHOOP's §4. */
export const erasedOnDisconnect: readonly Provider[] = ['coros', 'oura', 'whoop'];
export type ConnectionState = 'connected' | 'disconnected' | 'reconnect' | 'syncing' | 'attention';
/** What a connection's screen prints under its state: the last sync, a short label when it needs a look. */
export type ConnectionDetail = { lastSync: string | null; notice: string | null };
/** `official`: the connections that sign in through their official flow, in the sign-in sheet; `closed`: the ones
 * not offered (no row, no button: Garmin while its official connection is not open, its former login being closed). */
export type Connections = { user_id: number; name: string; providers: Record<Provider, ConnectionState>;
  details: Record<Provider, ConnectionDetail>; official: Provider[]; closed: Provider[] };
/** The two actions of a connection's screen, and the link of COROS's or Strava's sign-in sheet. */
export type ConnectionAction = { provider: Provider; kind: 'sync' | 'disconnect' | 'link' };
/** Each connection's name on screen. Garmin's is its app's full name (its brand guidelines, « Authenticating
 * applications »: « Garmin Connect », never abbreviated): its buttons, its confirmation, its sign-in message. */
export const providerNames: Record<Provider, string> = { coros: 'COROS', garmin: 'Garmin Connect', polar: 'Polar', oura: 'Oura',
  whoop: 'WHOOP', withings: 'Withings', wahoo: 'Wahoo', strava: 'Strava' };
const states: ConnectionState[] = ['connected', 'disconnected', 'reconnect', 'syncing', 'attention'];
const empty: ConnectionDetail = { lastSync: null, notice: null };

function detail(value: unknown): ConnectionDetail {
  if (!value || typeof value !== 'object') return empty;
  const d = value as Record<string, unknown>;
  const lastSync = typeof d.last_sync === 'string' && Number.isFinite(Date.parse(d.last_sync)) ? d.last_sync : null;
  const notice = typeof d.notice === 'string' && d.notice.length <= 200 ? d.notice : null;
  return { lastSync, notice };
}

/** The providers a `{ garmin: true }` map names (an older server sends none). */
function flagged(value: unknown): Provider[] {
  const map = (value && typeof value === 'object' ? value : {}) as Record<string, unknown>;
  return providers.filter(key => map[key] === true);
}

export function readConnections(value: unknown, url: string, nonce: string): Connections | null {
  if (!trusted(url, '/mobile/connections') || !value || typeof value !== 'object') return null;
  const data = value as Record<string, unknown>;
  if (data.type !== 'connections' || data.nonce !== nonce || !Number.isSafeInteger(data.user_id) ||
      typeof data.name !== 'string' || !data.providers || typeof data.providers !== 'object') return null;
  const sent = data.providers as Record<string, unknown>;
  const missing = optional.filter(key => sent[key] === undefined);
  if (!providers.every(key => missing.includes(key) || states.includes(sent[key] as ConnectionState))) return null;
  const status = Object.fromEntries(providers.map(key =>
    [key, missing.includes(key) ? 'disconnected' : sent[key]])) as Record<Provider, ConnectionState>;
  // An older server sends no details: the screens then print the state alone.
  const details = (data.details && typeof data.details === 'object' ? data.details : {}) as Record<string, unknown>;
  return { user_id: data.user_id as number, name: data.name, providers: status,
    details: Object.fromEntries(providers.map(key => [key, detail(details[key])])) as Record<Provider, ConnectionDetail>,
    official: flagged(data.official), closed: [...new Set([...flagged(data.closed), ...missing])] };
}

/** An action's answer: its short result, and for « link » the sign-in sheet's page (PaceForge's, for that provider). */
export function readActionReply(value: unknown, action: ConnectionAction): { result: string | null; link: string | null } {
  const data = (value && typeof value === 'object' ? value : {}) as Record<string, unknown>;
  const result = typeof data.result === 'string' && data.result.length <= 200 ? data.result : null;
  const link = action.kind === 'link' && typeof data.link === 'string' &&
    trusted(data.link, `/mobile/oauth/${action.provider}`) ? data.link : null;
  return { result, link };
}

export function connectionLabel(state?: ConnectionState) {
  switch (state) {
    case 'connected': return 'Connecté';
    case 'syncing': return 'Synchronisation en cours';
    case 'reconnect': return 'À reconnecter';
    case 'attention': return 'Synchronisation à vérifier';
    case 'disconnected': return 'Non connecté';
    default: return 'État à vérifier';
  }
}

/** The outcome code the sign-in sheet closes with (paceforge://devices?connection=…&result=…), said in French. */
export function signInResult(url: string | null, provider: Provider): string {
  let code = '';
  try { code = url ? new URL(url).searchParams.get('result') || '' : ''; } catch { /* no code */ }
  return { ok: `${providerNames[provider]} connecté. Tes données arrivent.`, cancelled: 'Connexion annulée.',
    failed: 'La connexion n’a pas abouti. Réessaie.', expired: 'Le lien a expiré. Réessaie.' }[code] ?? '';
}
