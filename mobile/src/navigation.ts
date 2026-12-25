import { ORIGIN, trusted } from './api';

export type Tab = 'health' | 'courses' | 'coaching' | 'devices';
// The site's order (its header and its phone bar): Santé first, the app's first screen, then Coaching, Courses. The
// activities are in Coaching (its « Liste » is /activities, an activity's page too): no tab of their own.
export const tabs = [['health', 'Santé'], ['coaching', 'Coaching'], ['courses', 'Courses']] as const;
export const destinations: Record<Exclude<Tab, 'devices'>, string> = { health: '/sante', courses: '/simulator', coaching: '/coaching' };
export function prepareNavigationScript(nonce: string): string {
  return `Promise.resolve().then(() => window.paceforgeBeforeLeave?.()).then(() => window.paceforgeTabs?.beforeLeave?.()).then(() => {
    window.paceforgeRememberPage?.();
    window.ReactNativeWebView.postMessage(JSON.stringify({type:'navigation-ready',nonce:${JSON.stringify(nonce)},page_url:location.href,tabs_ready:typeof window.paceforgeTabs?.navigate==='function' && typeof window.paceforgeTabs?.cancel==='function' && typeof window.paceforgeTabs?.beforeLeave==='function',ok:true}));
  }).catch(() => window.ReactNativeWebView.postMessage(JSON.stringify({type:'navigation-ready',nonce:${JSON.stringify(nonce)},page_url:location.href,ok:false}))); true;`;
}
// Older server documents report an explicit fallback. The native save nonce
// remains separate from the web navigation nonce and is still checked first.
export function tabNavigationScript(destination: string, nonce: string): string {
  return `(async function () {
    const fallback = () => window.ReactNativeWebView.postMessage(JSON.stringify({type:'tab-navigation',nonce:${JSON.stringify(nonce)},url:${JSON.stringify(destination)},page_url:location.href,status:'fallback'}));
    try { if (typeof window.paceforgeTabs?.navigate !== 'function' || typeof window.paceforgeTabs?.cancel !== 'function' || typeof window.paceforgeTabs?.beforeLeave !== 'function' || !await window.paceforgeTabs.navigate(${JSON.stringify(destination)}, ${JSON.stringify(nonce)})) fallback(); }
    catch (_) { fallback(); }
  })(); true;`;
}
// WKWebView may report the frame's original full-load request URL after a
// history change. Only this same trusted frame, on a page that changes in place,
// can carry its current logical URL; routed pairing and authentication guards remain exact.
export function messagePageUrl(transport: string, logical: string, frame: string, data: { page_url?: unknown }): string {
  return soft(transport) && soft(logical) && sameScreen(transport, frame) && data?.page_url === logical
    ? logical : transport;
}
// Android's WebView names the site alone (« https://paceforge.fr »), never the page, as the sender of a message
// (react-native-webview: WebMessageListener's sourceOrigin); iOS names the page. The site itself then says which page
// sent it (page_url), or it is the page shown. Without it no answer was ever recognised on Android: a connection's
// check, the account's, Health Connect's association waited until their time-out. Another origin is never renamed.
export function senderUrl(transport: string, raw: string, shown: string): string {
  if (transport !== ORIGIN) return transport;
  try {
    const page = JSON.parse(raw)?.page_url;
    if (typeof page === 'string' && trusted(page)) return page;
  } catch { /* not one of the site's messages: the checks that follow refuse it */ }
  return trusted(shown) ? shown : transport;
}
// Android's WebView says a load began each time the address changes (react-native-webview: doUpdateVisitedHistory), for
// a page changed in place too, whose end never comes. The document answers once it is complete, at once if it is.
export function pageShownScript(nonce: string): string {
  return `(function () {
    const shown = () => window.ReactNativeWebView.postMessage(JSON.stringify({type:'page-shown',nonce:${JSON.stringify(nonce)},page_url:location.href}));
    if (document.readyState === 'complete') shown(); else window.addEventListener('load', shown, { once: true });
  })(); true;`;
}
// The pages know their own way back and what a second touch on the active tab does (the site's static/js/back.js). An
// older page, without it: the tab's page.
export function tabAgainScript(path: string): string {
  return `if (typeof window.paceforgeTabAgain === 'function') window.paceforgeTabAgain(${JSON.stringify(path)}); else if (location.pathname !== ${JSON.stringify(path)}) location.href = ${JSON.stringify(path)}; true;`;
}
// Android's back key: the page's « Retour » when it has one, else it says so and the app decides.
export const backScript = `if (!window.paceforgeBack?.()) window.ReactNativeWebView.postMessage(JSON.stringify({ type: 'page-back', none: true })); true;`;
export function presentationScript(fontScale: number, healthName: string): string {
  return `window.paceforgeConfigurePage = () => {
    document.documentElement.style.fontSize = ${JSON.stringify(16 * fontScale + 'px')};
    document.documentElement.classList.toggle('pf-large-text', ${fontScale >= 1.4});
    document.querySelectorAll('[data-phone-connect]').forEach(el => el.href = 'paceforge://health');
    document.querySelectorAll('[data-phone-health]').forEach(el => el.textContent = ${JSON.stringify(healthName)});
  }; window.paceforgeConfigurePage(); true;`;
}
export function isBridgeUrl(url: string): boolean {
  return trusted(url) && ['/mobile/session', '/mobile/connections', '/mobile/connect'].includes(new URL(url).pathname);
}
export function screenUrl(url: string): string {
  return trusted(url) && !isBridgeUrl(url) ? url : ORIGIN + '/sante';
}
export function sameScreen(left: string, right: string): boolean {
  if (!trusted(left) || !trusted(right) || isBridgeUrl(left) || isBridgeUrl(right)) return false;
  const a = new URL(left), b = new URL(right);
  // Native navigation markers do not change the screen. Real filters and hash
  // destinations do: returning to a saved tab must not discard either of them.
  a.searchParams.delete('app_nav'); b.searchParams.delete('app_nav');
  return a.href === b.href;
}
export function withoutAnchor(url: string): string { return url.split('#')[0]; }
// The pages that take each other's place in one document (the site's static/js/tab-navigation.js, IN and OUT, the same
// lists; owner, 25 Dec 2026: « Uniformise toute lapp pour que ce soit fluide »): the tabs, Réglages and what opens from
// them. A consent, a sign-in, the chat's own page, a file or a page to print load a document of their own.
export function soft(url: string): boolean {
  if (!trusted(url)) return false;
  const path = new URL(url).pathname;
  return /^\/(sante|activities|coaching|simulator|settings)(\/|$)|^\/activity\/\d+$/.test(path) &&
    !/^\/sante\/consentement|^\/coaching\/(cal|agenda|discussion)(\/|$)|\/print$|^\/settings\/export/.test(path);
}
// The page read again where it is, without a new document (an older page: its address again).
export const reloadScript = `if (typeof window.paceforgeTabs?.reload === 'function') window.paceforgeTabs.reload(); else { const u = new URL(location.href); u.searchParams.set('app_nav', Date.now()); location.replace(u.href); } true;`;
export function refreshable(url: string): boolean {
  if (!trusted(url)) return false;
  const path = new URL(url).pathname;
  // No refresh gesture on account forms or unsaved course planning. Coaching has its own rule (reloadable).
  return path === '/sante' || path === '/activities';
}
// Coaching reads its plan again each time its page loads (the day, the new activities): there the pull gesture
// reloads the page itself, with no phone or provider sync and no soft replacement. Not on « Refaire le plan »,
// a form with answers to keep.
export function reloadable(url: string): boolean {
  if (!trusted(url)) return false;
  const u = new URL(url);
  return (u.pathname === '/coaching' && u.searchParams.get('refaire') !== '1') || u.pathname === '/coaching/athletes' ||
    /^\/coaching\/athletes\/\d+$/.test(u.pathname);
}
// The one link handed to the system that is not https: the Coaching calendar feed, so that Calendar offers the
// subscription. Exactly webcal://<the site's host>/coaching/cal/<token>.ics — no port, credentials, query or
// fragment, no other path — and nothing else gains a scheme exception. The WebView only asks about this origin
// (calendarOrigin in its originWhitelist); this check decides.
export const calendarOrigin = 'webcal://' + new URL(ORIGIN).host;
export function calendarFeedUrl(url: string): string | null {
  return typeof url === 'string' && url.startsWith(calendarOrigin + '/') &&
    /^\/coaching\/cal\/[A-Za-z0-9_-]{32,128}\.ics$/.test(url.slice(calendarOrigin.length)) ? url : null;
}
// Coaching › « Mon agenda »: the sign-in sheet of Google Agenda or Outlook. Exactly the site's
// /mobile/oauth/agenda/<google|microsoft> with a one-time ticket in its fragment (no query); nothing else opens a sheet
// from a page. The sheet closes on paceforge://agenda?connexion=…&resultat=…, a pair of codes « Mon agenda » says in
// one line (agendaReturnUrl): never a message, any page can link to the scheme.
const agendaProviders = ['google', 'microsoft'];
const agendaResults = ['ok', 'annule', 'expire', 'refus', 'organisation', 'panne'];
export const agendaScheme = 'paceforge://agenda';
export function agendaSheetUrl(url: string): { provider: string; url: string } | null {
  if (!trusted(url)) return null;
  const u = new URL(url);
  const match = /^\/mobile\/oauth\/agenda\/(google|microsoft)$/.exec(u.pathname);
  return match && !u.search && /^#[A-Za-z0-9_.:-]{20,512}$/.test(u.hash) ? { provider: match[1], url } : null;
}
export function agendaReturnUrl(provider: string, returned: string | null): string {
  let result = 'annule';
  try {
    const u = returned ? new URL(returned) : null;
    const code = u && returned!.startsWith(agendaScheme + '?') ? u.searchParams.get('resultat') : null;
    if (code && agendaResults.includes(code) && u!.searchParams.get('connexion') === provider) result = code;
  } catch { /* cancelled */ }
  const name = agendaProviders.includes(provider) ? provider : 'google';
  // Réglages › « Éviter mes rendez-vous » (owner, 2026-12-21: « un seul menu settings »), a path for openSettings
  return `/settings?outil=agenda&connexion=${name}&resultat=${result}#agenda`;
}
// Signing in without a password (the site's static/js/passkey.js asks the server for the link): exactly the site's
// /mobile/signin/<method> with a one-time token in its fragment, opened in the system's sign-in sheet, since a WebView
// has no passkey and Google refuses one. « ajouter » makes a passkey for the account already signed in.
const signInMethods = ['passkey', 'google', 'apple', 'ajouter'];
export const signInScheme = 'paceforge://signin';
export function signInSheetUrl(url: string): { method: string; url: string } | null {
  if (!trusted(url)) return null;
  const u = new URL(url);
  const method = /^\/mobile\/signin\/([a-z]+)$/.exec(u.pathname)?.[1];
  return method && signInMethods.includes(method) && !u.search && /^#[A-Za-z0-9_.:-]{20,512}$/.test(u.hash) ? { method, url } : null;
}
// Where the page goes once the sheet closed: the sign-in finished in the page (its session holds the secret the code is
// bound to), Réglages after a passkey was made, nowhere when it was closed by hand.
export function signInReturnUrl(method: string, returned: string | null): string | null {
  if (!returned || !returned.startsWith(signInScheme + '?')) return null;
  const query = new URLSearchParams(returned.slice(signInScheme.length + 1).split('#')[0]);
  const code = query.get('code');
  if (method === 'ajouter') return query.get('resultat') === 'ok' ? '/settings#passkeys' : null;
  return code && /^[A-Za-z0-9_.-]{20,1024}$/.test(code) ? `/auth/app/finish?code=${encodeURIComponent(code)}` : null;
}
// An event's invitation opened from its page in Safari (« Ouvrir dans l’app »): the same invitation, in the app, where
// the person is signed in already. Only a token of the shape the server makes, on this site.
export function invitationUrl(link: string): string | null {
  const match = typeof link === 'string' ? /^paceforge:\/\/evenement\/([A-Za-z0-9_-]{16,64})$/.exec(link) : null;
  return match ? `${ORIGIN}/coaching/evenements/invitation/${match[1]}` : null;
}
// « Envoyer le lien » of an event: Android's WebView has no share sheet of its own (navigator.share), the app opens the
// system's. Nothing but an invitation's address of this site, with its message.
export function sharedMessage(sender: string, data: unknown): string | null {
  const d = data as { type?: unknown; text?: unknown; url?: unknown } | null;
  if (!trusted(sender) || d?.type !== 'share' || typeof d.url !== 'string' || typeof d.text !== 'string' || d.text.length > 400) return null;
  const token = d.url.startsWith(ORIGIN + '/coaching/evenements/invitation/') ? d.url.split('/').pop()! : '';
  return invitationUrl('paceforge://evenement/' + token) === d.url ? `${d.text}\n${d.url}`.trim() : null;
}
export function tabForUrl(url: string): Tab | null {
  if (!trusted(url)) return null;
  const path = new URL(url).pathname;
  if (path === '/accueil') return 'health';
  // the lactate and muscle tests live under /sante but are opened from Coaching › Mes tests (the site lights Coaching too)
  if (/^\/sante\/(lactate|muscles)(\/|$)/.test(path)) return 'coaching';
  if (path === '/sante' || path.startsWith('/sante/')) return 'health';
  if (path === '/simulator' || path.startsWith('/simulator/')) return 'courses';
  if (path === '/coaching' || path.startsWith('/coaching/') || path === '/activities' || path.startsWith('/activity/')) return 'coaching';
  if (path === '/settings' || path.startsWith('/connections/') || path.startsWith('/mobile/')) return 'devices';
  return null;
}

// The same website retains its complete navigation in Safari. Inside the app,
// native navigation owns the tabs (no site header or tab bar); account/theme controls live in Settings.
export const appShellScript = `
  if (location.origin === ${JSON.stringify(ORIGIN)}) {
    window.paceforgeNativeRefresh = 2;
    // Every page that can takes the place of the one before in the same document (soft): an older shell knows it for
    // Santé and the activities only, and waits for a document elsewhere.
    window.paceforgeNativeSoft = 1;
    document.documentElement.classList.add('pf-native-refresh');
    // This shell has the native Coaching tab and hands the calendar's webcal:// link to the system: the pages hide
    // the entry card and « ‹ Activités » an older shell needs, and show « S’abonner au calendrier » (interface.css).
    window.paceforgeNativeCoaching = 1;
    document.documentElement.classList.add('pf-native-coaching');
    // It opens « Mon agenda »'s Google Agenda and Outlook sign-in in the system's sheet (Google refuses a WebView):
    // the pages show those buttons only then (an older shell keeps the address to paste).
    window.paceforgeNativeAgenda = 1;
    document.documentElement.classList.add('pf-native-agenda');
    // It opens the sign-in without a password in the same sheet (a passkey does not exist in a WebView).
    window.paceforgeNativeSignIn = 1;
    document.documentElement.classList.add('pf-native-signin');
    // Its Réglages is the site's /settings, one page (owner, 2026-12-16): the connection rows show there, their links
    // open the app's screens (an older shell lists them on its own screen and keeps « Gérer mes connexions »).
    window.paceforgeNativeSettings = 1;
    document.documentElement.classList.add('pf-native-settings');
    // It has no header of its own (owner, 2026-12-22): the tabs' pages show Réglages at the end of their title line.
    document.documentElement.classList.add('pf-native-compact');
    // iOS knows why this app would use the camera (NSCameraUsageDescription, app.json): the chat's file button may offer
    // « Prendre une photo » (an older shell is closed by iOS when it is touched; the page offers the files only there).
    window.paceforgeNativeCamera = 1;
    // An event's « Envoyer le lien » opens the system's share sheet through the app where the page cannot (Android).
    window.paceforgeNativeShare = 1;
    if (!window.paceforgeAppearanceObserver) {
      const reportAppearance = () => window.ReactNativeWebView?.postMessage(JSON.stringify({ type: 'appearance', dark: document.documentElement.classList.contains('dark') }));
      window.paceforgeAppearanceObserver = new MutationObserver(reportAppearance);
      window.paceforgeAppearanceObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
      reportAppearance();
    }
  }
  if (location.origin === ${JSON.stringify(ORIGIN)} && !document.getElementById('paceforge-native-shell')) {
    const style = document.createElement('style');
    style.id = 'paceforge-native-shell';
    style.textContent = '.pf-tabbar,.pf-top{display:none!important}';
    (document.head || document.documentElement).appendChild(style);
  }
  true;
`;
