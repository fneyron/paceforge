import React, { useEffect, useEffectEvent, useRef, useState } from 'react';
import { ActivityIndicator, AppState, BackHandler, Image, Linking, Platform, Pressable, Share, StyleSheet, Text, useColorScheme, useWindowDimensions, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import * as Crypto from 'expo-crypto';
import * as WebBrowser from 'expo-web-browser';
import { WebView, WebViewMessageEvent } from 'react-native-webview';
import { api, ApiError, authorized, Credentials, ORIGIN, rotateToken, rotationDue, trusted } from './src/api';
import { authorizationNeeded, authorize, collect, collectSleep, missing } from './src/health';
import { Pair } from './src/types';
import { consentIssue, due, fullDue, reportText, syncIssue, SyncReport, syncHealth, Trigger } from './src/sync';
import { KEYS, KeychainLocked, secure } from './src/secure';
import { backgroundBlock, backgroundPending, blockBackgroundSync, cancelBackgroundSync, disableBackgroundSync, enableBackgroundSync,
  onBackgroundReport, resetBackgroundState, skipSent, syncExclusively } from './src/background';
import type { Block } from './src/background-engine';
import { agendaReturnUrl, agendaScheme, agendaSheetUrl, appShellScript, backScript, calendarFeedUrl, calendarOrigin, destinations, invitationUrl, isBridgeUrl, messagePageUrl, pageShownScript, prepareNavigationScript, presentationScript, refreshable, reloadable, reloadScript, sameScreen, screenUrl, senderUrl, sharedMessage, signInReturnUrl, signInScheme, signInSheetUrl, soft, Tab, tabAgainScript, tabForUrl, tabNavigationScript, tabs, withoutAnchor } from './src/navigation';
import { ConnectionAction, Connections, Provider, providerNames, signInResult } from './src/connections';
import { acknowledge, inlineConnectionsScript, inlineSessionScript, Pending, retryBridgeScript, takeReply } from './src/bridge';
import { DeviceDetail, DevicesScreen } from './src/DevicesScreen';
import { Button, DeviceTheme } from './src/device-ui';
import { Skeleton } from './src/skeleton';
import { purgeOfflinePlans } from './src/offline-storage';
import { AccountRequest, accountScript, readAccount } from './src/page-account';
import { busyIntervals, calendarPage, phoneCalendarShellScript, PhoneRequest, phoneRequest, phoneSendScript } from './src/phone-calendar';
import { calendarAccess, openPhoneSettings, readPhoneEvents } from './src/phone-calendar-native';
import { accessScript, notificationsAsked, openedUrl, pushScript, readMorning, readSessions } from './src/reminders';
import { access, launchUrl, onTap, pushToken, scheduleReminders, turnOn } from './src/reminders-native';
import { readWidget } from './src/widget';
import { clearWidget, writeWidget } from './src/widget-native';
import { kindOf } from './src/problems';
import { pagePost, problems, userAgent } from './src/problems-native';
import { followUpdates, tellRefusedUpdate } from './src/updates-native';
import { PageStatusBar } from './src/status-bar';
import healthIcon from './assets/tabs/health.png';
import coachingIcon from './assets/tabs/coaching.png';
import coursesIcon from './assets/tabs/courses.png';

// the site's own tab icons (templates/base.html), tinted with the tab
const tabIcons = { health: healthIcon, coaching: coachingIcon, courses: coursesIcon };

const random = () => Array.from(Crypto.getRandomBytes(32), b => b.toString(16).padStart(2, '0')).join('');

function Companion() {
  const systemDark = useColorScheme() === 'dark';
  const { fontScale } = useWindowDimensions();
  const [leaving, setLeaving] = useState(false);
  const nextNavigation = useRef<{ nonce: string; from: string; go: () => void; timer: ReturnType<typeof setTimeout>; cancelledReading?: { from: string; target: string } } | null>(null);
  const retryNavigation = useRef<(() => void) | null>(null);
  const tabLocations = useRef<Record<string, string>>({});
  const shownAsked = useRef<string | null>(null);
  const endedUrl = useRef<string | null>(null);  // the document whose end was just said (onLoadEnd), until its navigation event
  const softNavigation = useRef<{ nonce: string; target: string; from: string } | null>(null);
  const suppressReadingNavigation = useRef(false);
  const cancelledReadingContext = useRef<{ from: string; target: string } | null>(null);
  const [tab, setTab] = useState<Tab>('health');
  const [url, setUrl] = useState(ORIGIN + '/sante');
  const [pair, setPair] = useState<Pair | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [pageRefreshing, setPageRefreshing] = useState(false);
  const [pageLoading, setPageLoading] = useState(true);
  const [userRefreshing, setUserRefreshing] = useState(false);
  const [refreshIssue, setRefreshIssue] = useState('');
  const refreshUnreached = useRef(false);  // the notice says a refresh did not reach the server, not a provider's error
  const [healthIssue, setHealthIssue] = useState('');
  const [dark, setDark] = useState(systemDark);
  const [showWeb, setShowWeb] = useState(false);
  const [bridgeDocument, setBridgeDocument] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [loadError, setLoadError] = useState('');
  const [last, setLast] = useState('');
  const [report, setReport] = useState<SyncReport | null>(null);
  const [detail, setDetail] = useState<DeviceDetail>(null);
  const [pagePath, setPagePath] = useState('');
  const [settingsAsked, setSettingsAsked] = useState(false);
  const [connectAsked, setConnectAsked] = useState<Provider | null>(null);  // a brand's « Connecter » tapped while the app was busy
  const [tapped, setTapped] = useState<string | null>(null);  // the page of a notification just tapped, not opened yet
  const detailRef = useRef<DeviceDetail>(null);
  const connectAfterCheck = useRef<Provider | null>(null);  // a web connect link, its state not read yet  // « Détails › » of a notice: the connections' list, where its cause is said
  detailRef.current = detail;
  const [connections, setConnections] = useState<Connections | null>(null);
  const [needsReconnect, setNeedsReconnect] = useState(false);
  // Web logout or another account in the web session: no background sync until confirmed.
  const [block, setBlock] = useState<Block>('');
  // A background launch (HealthKit, periodic task) mounts this screen without showing it:
  // the WebView would load Santé for nobody. It mounts on the first return to the foreground.
  const [webStarted, setWebStarted] = useState(AppState.currentState !== 'background');
  const stored = useRef(false);
  const storedJob = useRef<Promise<void>>(Promise.resolve());
  const reconciled = useRef(false);
  const rotationRefused = useRef(false);
  const syncTrigger = useRef<Trigger>('manual');
  const accountEpoch = useRef(0);
  const stoppedSync = useRef(new Error('sync cancelled'));
  const seenReceipt = useRef<{ userId: number; at: string } | null>(null);
  const backgroundRefresh = useRef<{ userId: number; at: string } | null>(null);
  const web = useRef<WebView>(null);
  // Who is signed in on the page shown (src/page-account): Settings replaces a page of another account.
  const pageAccount = useRef<number | null>(null);
  const accountAsked = useRef<AccountRequest | null>(null);
  // « Plans hors connexion » is gone (owner, 2026-12-21): the copies an earlier version kept are erased, once
  // the keychain can be read (a locked phone: again when the app is next active).
  useEffect(() => {
    let done = false;
    const purge = () => { if (!done) purgeOfflinePlans().then(() => { done = true; }, () => {}); };
    purge();
    const subscription = AppState.addEventListener('change', state => { if (state === 'active') purge(); });
    return () => subscription.remove();
  }, []);
  // Every error message shown is told, with where it was (docs/problemes.md; the owner had no idea of them, 25 Dec 2026)
  const sendProblems = useEffectEvent(() => {
    const page = documentReady.current && trusted(documentUrl.current) && !isBridgeUrl(documentUrl.current);
    void problems.send(page ? body => web.current?.injectJavaScript(pagePost(body)) : undefined);
  });
  const shown = useEffectEvent((message: string) => {
    const kind = message && kindOf(message);
    if (!kind) return;
    problems.tell({ kind, message, screen: tab === 'devices' && !showWeb ? `/app/${detail || 'reglages'}` : pagePath || `/app/${tab}`,
      brand: tab === 'devices' && detail && detail !== 'health' ? detail : '' });
    sendProblems();
  });
  useEffect(() => { shown(error); }, [error]);
  useEffect(() => { shown(loadError); }, [loadError]);
  useEffect(() => { shown(healthIssue); }, [healthIssue]);
  useEffect(() => { shown(refreshIssue); }, [refreshIssue]);
  useEffect(() => {
    const seen = (state: string) => { problems.onScreen(state === 'active'); if (state === 'active') sendProblems(); };
    seen(AppState.currentState);
    const subscription = AppState.addEventListener('change', seen);
    return () => subscription.remove();
  }, []);
  useEffect(() => { if (!pageLoading) sendProblems(); }, [pageLoading]);
  // A correction received over the air restarts the app: never while something of the athlete's is under way, nor over
  // what a notification or a link has just asked for.
  const lastLink = useRef(0);
  const signingIn = useRef(false);
  const idle = useEffectEvent(() => !lock.current && !pending.current && !nextNavigation.current && !softNavigation.current &&
    !phoneReading.current && !signingIn.current && !tapped && Date.now() - lastLink.current > 5000);
  useEffect(() => {
    tellRefusedUpdate();
    const follow = followUpdates(() => idle());
    void follow(AppState.currentState);
    const subscription = AppState.addEventListener('change', state => { void follow(state); });
    return () => subscription.remove();
  }, []);
  const pending = useRef<Pending | null>(null);
  const lock = useRef(false);
  const lastAttempt = useRef(0);
  const syncFull = useRef(true);
  const documentReady = useRef(false);
  const pageLoadFailed = useRef(false);
  // The site being replaced by its next version answers 502 to 504 for some 20 s: the page is asked again, under its loader
  const serverAway = useRef(0);  // since when (0: it answers)
  const askAgain = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inlineSync = useRef(false);
  // The app was put away during an account check asked inside the page: iOS stops the page's request and the timers.
  const checkPaused = useRef(false);
  const refreshSources = useRef(false);
  const recoveringProcess = useRef(false);
  const cloudRefresh = useRef(false);
  const deferredRefresh = useRef<boolean | null>(null);
  const watchdog = useRef<ReturnType<typeof setTimeout> | null>(null);
  const webLocation = useRef(ORIGIN + '/sante');
  const documentUrl = useRef(ORIGIN + '/sante');
  const frameUrl = useRef(ORIGIN + '/sante');
  const frameLoading = useRef(true);
  const navigationId = useRef(0);
  const recoveringBridge = useRef(false);
  const syncReturn = useRef<{ tab: Tab; url: string; showWeb: boolean } | null>(null);
  // The site's effective theme, once it reported it, wins over the system scheme.
  const webAppearance = useRef(false);
  const canGoBack = useRef(false);
  // The page shown knows its way back (static/js/back.js said so), and whether it shows one.
  const pageKnowsBack = useRef(false);
  const [pageBack, setPageBack] = useState(false);
  // What a connection's sign-in sheet ended with, said once the status read after it lands.
  const afterRefresh = useRef('');
  // The consent page was opened (its box, or Santé's « J'accepte », posts there): back on a reading screen, the
  // phone's refused measurements are sent at once instead of at the next due sync.
  const consentSeen = useRef(false);
  // History entries since the last bridge document (pairing, session or connections
  // check), counted from the navigation events: the back key walks only these. A bridge
  // document is never a place to go back to: its load is refused, or it reloads the
  // screen on top of it and the history never ends, so the app could not be left any more.
  const documents = useRef(0);
  const lastDocument = useRef('');
  // « Mon agenda » › « Calendrier de l’iPhone »: one reading at a time; back from the phone's settings, the page reads again.
  const phoneReading = useRef(false);
  const phoneSettingsOpened = useRef(false);

  // A locked phone (background launch) cannot read the keychain: this is never « not
  // paired ». The read is retried on the first return to the foreground.
  const readStored = useEffectEvent(async () => {
    try {
      await secure.prepare().catch(e => { if (e instanceof KeychainLocked) throw e; });
      const [saved, time, receipt, blocked] = await Promise.all([secure.recover(KEYS.pair), secure.get(KEYS.last),
        secure.get(KEYS.sync), backgroundBlock()]);
      const account = saved ? JSON.parse(saved) as Pair : null;
      const previous = receipt ? JSON.parse(receipt) as SyncReport : null;
      stored.current = true;
      setPair(account); setLast(time || ''); setBlock(blocked);
      if (previous && previous.userId === account?.user_id) {
        seenReceipt.current = { userId: previous.userId, at: previous.lastReceivedAt };
        setReport(previous); setNeedsReconnect(!!previous?.reconnect);
      } else if (account) seenReceipt.current = { userId: account.user_id, at: '' };
    } catch (e) {
      if (e instanceof KeychainLocked) return;
      stored.current = true;
      setError('Impossible de lire l’association. Reconnecte le téléphone.');
    }
    setReady(true);
  });
  // Serialized: a request during a read (the user's tap during a background launch)
  // waits for it, then reads again only if that read was refused.
  const loadStored = useEffectEvent(() => {
    storedJob.current = storedJob.current.then(() => stored.current ? undefined : readStored());
    return storedJob.current;
  });
  // Background runs keep the receipt up to date while the app is away.
  const rereadReceipt = useEffectEvent(async () => {
    if (lock.current || !pair || block) return;
    const epoch = accountEpoch.current;
    try {
      const [time, receipt] = await Promise.all([secure.get(KEYS.last), secure.get(KEYS.sync)]);
      const previous = receipt ? JSON.parse(receipt) as SyncReport : null;
      if (epoch !== accountEpoch.current || lock.current || previous?.userId !== pair.user_id) return;
      backgroundReport(previous); setLast(time || '');
      flushBackgroundRefresh();
    } catch { /* the receipt on screen stays */ }
  });
  const backgroundReport = useEffectEvent((r: SyncReport) => {
    if (lock.current || !pair || block || r.userId !== pair.user_id) return;
    const seen = seenReceipt.current;
    if (r.trigger === 'background' && r.lastReceivedAt && seen?.userId === r.userId && seen.at !== r.lastReceivedAt) {
      backgroundRefresh.current = { userId: r.userId, at: r.lastReceivedAt };
    }
    seenReceipt.current = { userId: r.userId, at: r.lastReceivedAt };
    setReport(r); if (r.lastReceivedAt) setLast(r.lastReceivedAt);
    if (r.reconnect) setNeedsReconnect(true);
    if (!r.pending) flushBackgroundRefresh();
  });
  const flushBackgroundRefresh = useEffectEvent(() => {
    const change = backgroundRefresh.current;
    if (!change) return;
    if (!pair || block || change.userId !== pair.user_id) { backgroundRefresh.current = null; return; }
    if (AppState.currentState !== 'active' || lock.current || softNavigation.current || cloudRefresh.current || !documentReady.current ||
      !webVisible || !refreshable(documentUrl.current)) return;
    backgroundRefresh.current = null;
    // Reuse the page's deferred DOM replacement: no provider sync, navigation,
    // spinner or reset of its scroll/selected dates after a background import.
    web.current?.injectJavaScript("if (window.paceforgeRefresh && ['/sante','/activities'].includes(location.pathname)) window.paceforgeRefresh.refresh(false); true;");
  });
  useEffect(() => onBackgroundReport(r => backgroundReport(r)), []);
  useEffect(() => {
    void loadStored();
    Linking.getInitialURL().then(u => { if (u) onAppLink(u); });
    const subscription = Linking.addEventListener('url', e => onAppLink(e.url));
    return () => { subscription.remove(); if (watchdog.current) clearTimeout(watchdog.current); if (nextNavigation.current) clearTimeout(nextNavigation.current.timer); if (askAgain.current) clearTimeout(askAgain.current); };
  }, []);

  useEffect(() => {
    web.current?.injectJavaScript(presentationScript(fontScale, Platform.OS === 'ios' ? 'Apple Santé' : 'Health Connect'));
  }, [fontScale]);
  // Native screens follow the system scheme until the site reports its own theme
  // (it does so again by itself when the system changes and its theme is automatic).
  useEffect(() => { if (!webAppearance.current) setDark(systemDark); }, [systemDark]);
  // Android hardware back: the page's own « Retour »; at a tab's page, Santé, then out of the app. A page that does
  // not know its way back (an older one): the WebView's own history, then the system default.
  const onHardwareBack = useEffectEvent(() => {
    if (tab === 'devices' && !showWeb && detail !== null) { openTab('devices'); return true; }  // a connection's own screen
    if (webVisible && !concealBridge && !concealLoading && !loadError && pageKnowsBack.current) {
      web.current?.injectJavaScript(backScript); return true;
    }
    if (webVisible && !concealBridge && !loadError && canGoBack.current && documents.current > 1) {
      documents.current -= 2; // the document gone back to is counted again once it has loaded
      web.current?.goBack(); return true;
    }
    return false;
  });
  useEffect(() => {
    if (Platform.OS !== 'android') return;
    const subscription = BackHandler.addEventListener('hardwareBackPress', () => onHardwareBack());
    return () => subscription.remove();
  }, []);

  // Coaching's local reminders (src/reminders.ts): a tap opens Coaching at that day, also from a cold start
  const openReminder = useEffectEvent((data: unknown) => {
    const target = openedUrl(data);
    if (target) { lastLink.current = Date.now(); setTapped(target); }
  });
  // A tap often comes while the app checks the account or syncs, as it does on opening: it waits for that, as a tab's
  // tap does (openTab), and is never dropped.
  const openTapped = useEffectEvent(() => {
    const target = tapped;
    if (!target || nextNavigation.current || (lock.current && (!inlineSync.current || pending.current))) return;
    setTapped(null);
    afterSave(() => {
      setTab('coaching'); setShowWeb(false); setDetail(null); setError(''); setStatus('');
      tabLocations.current.coaching = target;
      loadScreen(target);
    });
  });
  useEffect(() => { if (tapped) openTapped(); }, [tapped, busy, leaving, status]);
  useEffect(() => {
    launchUrl().then(data => { if (data) openReminder(data); }).catch(() => {});
    return onTap(data => openReminder(data));
  }, []);

  const onAppLink = useEffectEvent((link: string) => {
    lastLink.current = Date.now();
    if (link === 'paceforge://privacy') openSettings('/mobile/privacy');
    if (link === 'paceforge://devices') openTab('devices');
    if (link === 'paceforge://health') openHealth();
    if (link === 'paceforge://coaching') openTab('coaching');
    const invitation = invitationUrl(link);
    if (invitation) setTapped(invitation);
  });

  function finish() { lock.current = false; pending.current = null; setBusy(false); if (watchdog.current) clearTimeout(watchdog.current); }
  function cancelSoftNavigation() {
    if (!softNavigation.current) {
      if (documentReady.current && soft(documentUrl.current)) {
        suppressReadingNavigation.current = true;
        web.current?.injectJavaScript('window.paceforgeTabs?.cancel?.(); true;');
      }
      return false;
    }
    // Invalidate the reply before the web cancellation: a queued old ready
    // cannot select a reading tab over Settings or another native screen.
    cancelledReadingContext.current = { from: softNavigation.current.from, target: softNavigation.current.target };
    softNavigation.current = null;
    // A web history commit may already precede its native callback. Until a
    // deliberate return, use the existing routed account bridge, never bind an
    // inline identity request to the previous logical URL.
    documentReady.current = false; suppressReadingNavigation.current = true;
    web.current?.injectJavaScript('window.paceforgeTabs?.cancel?.(); true;');
    return true;
  }
  function loadScreen(destination: string) {
    suppressReadingNavigation.current = !soft(destination);
    if (!softNavigation.current && documentReady.current && sameScreen(destination, documentUrl.current)) return;
    // WKWebView's actual document may differ from its last React source prop.
    // A fresh URL guarantees a real navigation, even when returning to that prop.
    const target = new URL(screenUrl(destination));
    target.searchParams.set('app_nav', `${Date.now()}-${++navigationId.current}`);
    if (!changeInPlace(target.href)) loadFullScreen(target.href);
  }
  /** The next page in the document already loaded: the page shown stays until it is there. */
  function changeInPlace(target: string) {
    if (!documentReady.current || !soft(documentUrl.current) || !soft(target)) return false;
    const nonce = random();
    softNavigation.current = { nonce, target, from: documentUrl.current };
    setLoadError('');
    web.current?.injectJavaScript(tabNavigationScript(target, nonce));
    return true;
  }
  function loadFullScreen(target: string) {
    cancelledReadingContext.current = null; softNavigation.current = null;
    web.current?.injectJavaScript('window.paceforgeTabs?.clear(); true;');
    documentReady.current = false;
    setLoadError(''); setPageLoading(true); setUrl(target);
  }
  function refreshPage(sources = false) {
    backgroundRefresh.current = null;
    web.current?.injectJavaScript(`if (window.paceforgeRefresh && ['/sante','/activities'].includes(location.pathname)) window.paceforgeRefresh.refresh(${sources}); else { const u = new URL(${JSON.stringify(screenUrl(webLocation.current))}); u.searchParams.set('app_nav', Date.now()); location.replace(u.href); } true;`);
  }
  function restoreSync(refresh = false) {
    const back = syncReturn.current;
    syncReturn.current = null;
    if (inlineSync.current) {
      inlineSync.current = false;
      if (isBridgeUrl(documentUrl.current)) {
        if (refresh && refreshable(webLocation.current)) deferredRefresh.current = refreshSources.current;
        loadScreen(webLocation.current);
      } else if (refresh && refreshable(webLocation.current)) {
        if (documentReady.current) refreshPage(refreshSources.current);
        else deferredRefresh.current = refreshSources.current;
      }
      return;
    }
    if (back || isBridgeUrl(url) || isBridgeUrl(documentUrl.current)) loadScreen(back?.url || webLocation.current);
    if (refresh && refreshSources.current && back) deferredRefresh.current = true;
    if (back) { setTab(back.tab); setShowWeb(back.showWeb); }
  }
  function recoverBridge() {
    if (pending.current || lock.current || recoveringBridge.current) return;
    recoveringBridge.current = true;
    loadScreen(webLocation.current);
  }
  function fail(e: unknown) {
    const connectionCheck = pending.current?.kind === 'connections';
    if (e instanceof ApiError && e.status === 401) setNeedsReconnect(true);
    // A timeout must leave an actionable screen, never the hidden bridge document.
    if (pending.current) { web.current?.stopLoading(); setShowWeb(false); }
    restoreSync();
    const message = e instanceof Error ? e.message : 'La synchronisation a échoué. Réessaie.';
    setError(message); if (!connectionCheck) setHealthIssue(message); setUserRefreshing(false); finish();
  }
  /** `overRefresh`: a connection read or opened while the page reads its services again (up to two minutes, COROS): the two
   * do not touch, and « Connecter » did nothing until then. */
  function start(overRefresh = false) { if (lock.current || (cloudRefresh.current && !overRefresh) || !ready) return false; lock.current = true; setBusy(true); setError(''); return true; }
  /** An account check asked inside the page shown, whose answer cannot come any more (the page was left, or the app put
   * away): dropped without a notice, since nothing failed. The next reading screen or return asks again at once. */
  function dropInlineCheck() {
    const task = pending.current;
    if (task?.kind !== 'check' || !task.pageUrl) return false;
    lastAttempt.current = 0; checkPaused.current = false;
    restoreSync(); setStatus(''); setUserRefreshing(false); finish();
    return true;
  }
  function guard() {
    if (watchdog.current) clearTimeout(watchdog.current);
    // Inside the page, the request gives up by itself after 25 s (src/bridge.ts) and the tabs wait for it.
    const inlineCheck = pending.current?.kind === 'check' && !!pending.current.pageUrl;
    watchdog.current = setTimeout(() => {
      // Back in the app, an overdue timer can run before the app is said active again.
      if ((checkPaused.current || AppState.currentState !== 'active') && dropInlineCheck()) return;
      if (pending.current) fail(new Error('La connexion au compte prend trop de temps. Vérifie le réseau ou connecte-toi, puis réessaie.'));
    }, inlineCheck ? 30000 : 60000);
  }
  // An explicit web logout: nothing of the account may finish, and
  // background sync stops until the account is confirmed again. The logout is a POST form
  // (Android never asks onShouldStartLoadWithRequest for a POST), so the navigation itself
  // is watched; the request hook stays as a fallback. Once per logout document.
  const logoutSeen = useRef(false);
  function leaveSession() {
    if (logoutSeen.current) return;
    logoutSeen.current = true;
    cancelAccountWork(true); pageAccount.current = null; accountAsked.current = null; setBlock('logout'); void blockBackgroundSync('logout').catch(() => {});
    // the reminders and the widget belong to the account that left
    void scheduleReminders([]).catch(() => {}); try { clearWidget(); } catch { /* no widget in this build */ }
  }
  function cancelAccountWork(release = false) {
    accountEpoch.current++;
    cancelledReadingContext.current = null; softNavigation.current = null;
    web.current?.injectJavaScript('window.paceforgeTabs?.clear(); true;');
    backgroundRefresh.current = null;
    pending.current = null;
    syncReturn.current = null;
    inlineSync.current = false;
    if (watchdog.current) clearTimeout(watchdog.current);
    if (nextNavigation.current) { clearTimeout(nextNavigation.current.timer); nextNavigation.current = null; setLeaving(false); }
    cancelBackgroundSync();
    if (release) { setUserRefreshing(false); finish(); }
  }
  async function associate() {
    if (!start(true)) return;
    cancelAccountWork();
    const epoch = accountEpoch.current;
    try {
      const verifier = random(); const challenge = await Crypto.digestStringAsync(Crypto.CryptoDigestAlgorithm.SHA256, verifier);
      if (epoch !== accountEpoch.current) return;
      const target = `${ORIGIN}/mobile/connect?challenge=${challenge}&platform=${Platform.OS}`;
      syncReturn.current = null;
      pending.current = { kind: 'pair', verifier, challenge, url: target };
      setUrl(target); setShowWeb(true); setStatus('Confirme le compte auquel envoyer les mesures.'); guard();
    } catch (e) { if (epoch === accountEpoch.current) fail(e); }
  }
  // `ask`: the « Synchroniser » button, which also offers a permission not granted yet (Health Connect).
  function sync(quiet = false, consent = false, forceSources = false, ask = false) {
    if (!pair || !start()) return;
    setHealthIssue(''); consentSeen.current = false;
    syncTrigger.current = quiet && !forceSources ? 'auto' : 'manual';
    syncReturn.current = quiet ? { tab, url: screenUrl(webLocation.current), showWeb } : null;
    const nonce = random(), target = `${ORIGIN}/mobile/session?nonce=${nonce}`;
    inlineSync.current = quiet && documentReady.current && refreshable(documentUrl.current);
    refreshSources.current = forceSources;
    pending.current = { kind: 'check', nonce, url: target, consent, ask,
      ...(inlineSync.current ? { pageUrl: webLocation.current } : {}) };
    // A pull or a manual sync reads the 7-day overlap; the history only when its reread is due.
    syncFull.current = fullDue(report);
    lastAttempt.current = Date.now(); checkPaused.current = false; setStatus('Vérification du compte…');
    if (inlineSync.current) web.current?.injectJavaScript(inlineSessionScript(pending.current));
    else { setTab('devices'); setDetail('health'); setShowWeb(false); setUrl(target); }
    guard();
  }
  function refresh() {
    if (lock.current || cloudRefresh.current || !documentReady.current) return;
    setUserRefreshing(true); setRefreshIssue(''); setHealthIssue(''); setError('');
    if (pair && !needsReconnect) sync(true, false, true);
    else {
      if (pair && needsReconnect) setHealthIssue('Reconnecte le téléphone dans Réglages.');
      refreshPage(true);
    }
  }
  /** Coaching's refresh: its page reads the plan again, in place (no phone or provider sync starts from there). */
  function reloadPage() {
    if (lock.current || cloudRefresh.current || !documentReady.current || !reloadable(documentUrl.current)) return;
    web.current?.injectJavaScript(reloadScript);
  }
  async function upload(account: Pair, consent = false, ask = false) {
    const epoch = accountEpoch.current;
    const current = () => { if (epoch !== accountEpoch.current) throw stoppedSync.current; };
    pending.current = null; if (watchdog.current) clearTimeout(watchdog.current);
    if (!inlineSync.current) { setShowWeb(false); setTab('devices'); setDetail('health'); }
    let refresh = false;
    try {
      // One sync at a time, also with a background run (another runtime on Android).
      await syncExclusively(async () => {
        current();
        // Updates are automatic once Santé is connected (owner, 2026-10-17): no switch. A permission sheet never
        // presented (a category an update added) opens by itself in the foreground; Android also asks to read in
        // the background. A newly allowed category is read over the whole history.
        const asked = consent || await authorizationNeeded(ask);
        if (asked) { current(); setStatus('Choisis les données à partager…'); await authorize(Platform.OS === 'android'); }
        const full = asked || syncFull.current;
        let credentials: Pair = account;
        const keep = async (next: Credentials) => {
          current();
          credentials = { ...credentials, token: next.token, prev_token: next.prev_token };
          await secure.rewrite(KEYS.pair, JSON.stringify(credentials)); setPair(credentials);
        };
        // Days and nights the server already confirmed (here or in a background run) are not sent again.
        const skip = await skipSent(account.user_id);
        const result = await syncHealth({
          userId: account.user_id, full, previous: report, trigger: consent ? 'manual' : syncTrigger.current,
          daily: () => { current(); return collect(() => setStatus('Lecture des mesures quotidiennes…'), full ? 30 : 7); },
          sleep: () => { current(); return collectSleep(() => setStatus('Lecture du sommeil…'), full ? 60 : 7); },
          send: (path, body, meta) => authorized(credentials,
            token => { current(); return api(path, 'POST', body, token, { headers: { 'X-PaceForge-Read-At': meta.readAt } }); }, keep),
          progress: setStatus,
          save: async receipt => {
            current();
            await secure.set(KEYS.sync, JSON.stringify(receipt)); setReport(receipt);
            seenReceipt.current = { userId: receipt.userId, at: receipt.lastReceivedAt };
            if (receipt.lastReceivedAt) {
              await secure.set(KEYS.last, receipt.lastReceivedAt); setLast(receipt.lastReceivedAt);
            }
          },
          unsent: skip.unsent, sent: skip.sent,
        });
        current();
        await skip.commit().catch(() => { /* sent again next time */ });
        setNeedsReconnect(result.reconnect); setStatus(reportText(result));
        refresh = result.received > 0 || refreshSources.current;
        setHealthIssue(syncIssue(result, Platform.OS === 'ios' ? 'Apple Santé' : 'Health Connect'));
        if (!result.reconnect && !rotationRefused.current && rotationDue(credentials.rotated_at)) {
          // Foreground only. The old token stays valid while still used (7 days after its last use),
          // until the new one is first used.
          await rotateToken(credentials, async next => { current(); await secure.rewrite(KEYS.pair, JSON.stringify(next)); setPair(next); })
            .catch(e => { if (e instanceof ApiError && [404, 405].includes(e.status)) rotationRefused.current = true; });
        }
      });
    } catch (e) { if (epoch === accountEpoch.current && e !== stoppedSync.current) fail(e); } finally {
      if (epoch === accountEpoch.current) {
        if (!refresh || !refreshable(webLocation.current)) setUserRefreshing(false);
        restoreSync(refresh); finish();
      }
    }
  }
  /** A document is there: loaded whole, or changed in place where Android had said a load began. */
  function pageLoaded(loaded: string) {
    if (suppressReadingNavigation.current && soft(loaded)) return;
    if (askAgain.current) return;  // the end of the proxy's own page: the loader stays until the next try
    setPageLoading(false);
    if (!pageLoadFailed.current) serverAway.current = 0;
    try { setPagePath(new URL(loaded).pathname); } catch { setPagePath(''); }
    if (frameLoading.current) { frameUrl.current = loaded; frameLoading.current = false; }
    if (pageLoadFailed.current) return;
    if (!isBridgeUrl(loaded) && trusted(loaded)) {
      accountAsked.current = { nonce: random(), url: loaded };
      web.current?.injectJavaScript(accountScript(accountAsked.current.nonce));
    }
    if (isBridgeUrl(loaded)) {
      documentUrl.current = loaded; documentReady.current = false; setBridgeDocument(true);
      if (pending.current) web.current?.injectJavaScript(retryBridgeScript);
      else recoverBridge();
      return;
    }
    documentReady.current = true;
    // the document now shown, whatever it is (Réglages' /settings included): a tab's soft change or a « same
    // screen » check must never read a page this one replaced
    if (trusted(loaded)) documentUrl.current = loaded;
    if (refreshable(loaded)) {
      documentUrl.current = loaded; setBridgeDocument(false); recoveringBridge.current = false;
      documentReady.current = true;
      if (!lock.current || inlineSync.current) webLocation.current = loaded;
      if (deferredRefresh.current !== null) { const sources = deferredRefresh.current; deferredRefresh.current = null; refreshPage(sources); }
      else onForeground();
    }
  }
  function pageMoved(nav: { url: string; loading: boolean; canGoBack: boolean }) {
    // Android can say a document's end with « loading » still true (its progress not at 100 yet): an end is an end
    if (nav.loading && endedUrl.current === nav.url) nav = { ...nav, loading: false };
    endedUrl.current = null;
    canGoBack.current = nav.canGoBack;
    if (!trusted(nav.url) || (suppressReadingNavigation.current && soft(nav.url))) return;
    documentUrl.current = nav.url;
    if (nav.loading) {
      documentReady.current = false; cloudRefresh.current = false; setPageRefreshing(false);
    }
    const path = new URL(nav.url).pathname;
    if (!nav.loading) setPagePath(path);
    if (path === '/auth/logout') leaveSession(); else logoutSeen.current = false;
    if (path === '/sante/consentement') consentSeen.current = true;
    if (pending.current && (path.startsWith('/auth/') || path === '/')) {
      setShowWeb(true); if (watchdog.current) clearTimeout(watchdog.current);
    }
    if (!nav.loading && pending.current && !(pending.current.kind !== 'pair' && pending.current.pageUrl) && (path === '/accueil' || path === '/sante' || path === '/activities')) {
      setUrl(pending.current.url + "#resume-" + Date.now()); guard();
    }
    // Bridge completion can arrive before the final navigation event.
    // Those hidden pages must never turn into a visible device detail.
    if (isBridgeUrl(nav.url)) {
      documents.current = 0; lastDocument.current = nav.url;
      documentReady.current = false; setBridgeDocument(true);
      // the account to confirm is on screen: reading it takes the time it takes, only a load is timed
      if (pending.current?.kind === 'pair' && !nav.loading) { if (watchdog.current) clearTimeout(watchdog.current); }
      else if (pending.current) guard();
      if (pending.current?.kind === 'check') setShowWeb(false);
      if (!nav.loading) recoverBridge();
      return;
    }
    if (!nav.loading) { setBridgeDocument(false); recoveringBridge.current = false; }
    // Every history entry is reported here: full loads, the reading tabs' pushState
    // navigations and hash changes, and the entries gone back to (not a reload).
    if (!nav.loading && nav.url !== lastDocument.current) { documents.current++; lastDocument.current = nav.url; }
    if (!nav.loading && !pending.current && (!lock.current || inlineSync.current) && webVisible) {
      webLocation.current = nav.url;
      const next = tabForUrl(nav.url);
      if (next) {
        if (next !== 'devices') tabLocations.current[next] = nav.url;
        setTab(next); setShowWeb(next === 'devices');
      } else if (path.startsWith('/auth/')) tabLocations.current = {};
    }
  }
  async function message(event: WebViewMessageEvent) {
    const transportUrl = senderUrl(event.nativeEvent.url, event.nativeEvent.data, documentUrl.current);
    if (transportUrl !== event.nativeEvent.url) event = { ...event, nativeEvent: { ...event.nativeEvent, url: transportUrl } };
    // The transport frame stays bound to its last full load. Logical reading
    // URLs are accepted only with explicit page metadata and existing nonces.
    try {
      const data = JSON.parse(event.nativeEvent.data);
      const task = softNavigation.current, save = nextNavigation.current;
      const cancelledSavePage = data?.type === 'navigation-ready' && save?.cancelledReading && data.nonce === save.nonce &&
        [save.cancelledReading.from, save.cancelledReading.target].includes(data.page_url) ? data.page_url : null;
      let logical = documentUrl.current;
      if (cancelledSavePage) logical = cancelledSavePage;
      else if (data?.type === 'tab-navigation' && data.status === 'ready' && task && data.nonce === task.nonce) logical = task.target;
      else if (data?.type === 'tab-location' && data.page_url === data.url && soft(data.url)) logical = data.url;
      const mapped = messagePageUrl(event.nativeEvent.url, logical, frameUrl.current, data);
      if (mapped !== event.nativeEvent.url) event = { ...event, nativeEvent: { ...event.nativeEvent, url: mapped } };
    } catch { /* Unrecognized payloads keep their original strict URL guards. */ }
    const account = readAccount(accountAsked.current, event.nativeEvent.data, event.nativeEvent.url);
    if (account !== undefined) {
      accountAsked.current = null;
      if (account !== null) pageAccount.current = account;  // a sign-in page keeps the last account known
      return;
    }
    if (trusted(event.nativeEvent.url)) {
      try {
        const data = JSON.parse(event.nativeEvent.data);
        const navigation = nextNavigation.current;
        if (data?.type === 'navigation-ready') {
          if (!navigation || data.nonce !== navigation.nonce) return;
          // A cancelled reading transition may have committed its history before
          // its native callback. Only its two captured URLs and this save nonce
          // can acknowledge the actual pane; ordinary plan guards stay exact.
          const cancelled = navigation.cancelledReading;
          const cancelledPage = cancelled && [cancelled.from, cancelled.target].includes(data.page_url) &&
            soft(transportUrl) && (sameScreen(transportUrl, frameUrl.current) || transportUrl === data.page_url)
            ? data.page_url as string : null;
          // Ordinary links can also start a soft reading navigation without a
          // native task. This fresh save nonce binds its current logical page
          // to the original reading frame before an inline account check.
          const readingPage = !cancelled && soft(navigation.from) && typeof data.page_url === 'string' &&
            soft(data.page_url) && soft(transportUrl) &&
            (sameScreen(transportUrl, frameUrl.current) || transportUrl === data.page_url) ? data.page_url as string : null;
          if (cancelled ? !cancelledPage : !readingPage && event.nativeEvent.url !== navigation.from) return;
          const actualPage = cancelledPage || readingPage;
          if (actualPage) {
            documentUrl.current = actualPage; webLocation.current = actualPage; cancelledReadingContext.current = null;
            if (data.tabs_ready === false) documentReady.current = false;
          }
          clearTimeout(navigation.timer); nextNavigation.current = null; setLeaving(false);
          if (data.ok === true) navigation.go();
          else {
            if (cancelledPage) {
              documentReady.current = true; suppressReadingNavigation.current = false;
              setTab(tabForUrl(cancelledPage) || 'health');
            }
            retryNavigation.current = navigation.go; setError(new URL(navigation.from).pathname.startsWith('/simulator') ? 'Ton plan n’a pas été enregistré. Réessaie avant de quitter cet écran.' : 'Les modifications n’ont pas pu être enregistrées. Réessaie avant de quitter cet écran.'); }
          return;
        }
        if (data?.type === 'tab-location' && data.url === event.nativeEvent.url &&
          soft(data.url) && !softNavigation.current && !pending.current) {
          documentUrl.current = data.url; webLocation.current = data.url;
          const current = tabForUrl(data.url);
          if (current && current !== 'devices') tabLocations.current[current] = data.url;
          return;
        }
        if (data?.type === 'page-shown') {
          if (!shownAsked.current || data.nonce !== shownAsked.current || !soft(data.page_url)) return;
          shownAsked.current = null;
          pageLoaded(data.page_url); pageMoved({ url: data.page_url, loading: false, canGoBack: canGoBack.current }); return;
        }
        if (data?.type === 'tab-navigation') {
          const task = softNavigation.current;
          if (!task || data.nonce !== task.nonce || data.url !== task.target) return;
          if (data.status === 'fallback' && sameScreen(event.nativeEvent.url, task.from)) {
            loadFullScreen(task.target); return;
          }
          if (data.status === 'cancelled' && sameScreen(event.nativeEvent.url, task.from)) {
            softNavigation.current = null; setTab(tabForUrl(task.from) || 'health');
            setError('La sauvegarde prend trop de temps. Réessaie dans un instant.'); return;
          }
          // The nonce names the task: an anchor left by the page's last form (« /settings#official-wahoo », after a
          // disconnection) is the same page. Refused, Réglages stayed on its loader for ever (25 Dec 2026).
          if (data.status !== 'ready' || !sameScreen(withoutAnchor(event.nativeEvent.url), withoutAnchor(task.target))) return;
          softNavigation.current = null; documentReady.current = true;
          documentUrl.current = event.nativeEvent.url; webLocation.current = event.nativeEvent.url;
          const next = tabForUrl(event.nativeEvent.url);
          if (next && next !== 'devices') tabLocations.current[next] = event.nativeEvent.url;
          if (next) { setTab(next); setShowWeb(next === 'devices'); }
          setPagePath(new URL(event.nativeEvent.url).pathname); setPageLoading(false);
          setLoadError(''); onForeground(); return;
        }
        if (data?.type === 'page-back') {
          if (data.none === true) { if (tab === 'health') BackHandler.exitApp(); else openTab('health'); }
          else { pageKnowsBack.current = true; setPageBack(data.link === true); }
          return;
        }
        if (data?.type === 'appearance' && typeof data.dark === 'boolean') { webAppearance.current = true; setDark(data.dark); return; }
        if (data?.type === 'coaching-reminders') {
          const sessions = readSessions(data);
          if (sessions) {
            // with a push token, the server sends both: « Séance du jour » as the plan reads it that morning, and
            // « C'était comment ? » right after the run (nothing is scheduled on the phone)
            // (without a plan: the invitations and the rest, on a phone that already lets notifications through)
            void pushToken(sessions.length > 0).then(token => {
              const script = pushScript(token, Platform.OS);
              if (script) web.current?.injectJavaScript(script);
              return scheduleReminders(sessions, new Date(), !!script, readMorning(data));
            }).catch(() => {});
          }
          const widget = readWidget(data);
          if (widget) { try { writeWidget(widget); } catch { /* an older build without the widget */ } }
          return;
        }
        const asked = notificationsAsked(event.nativeEvent.url, data);
        if (asked) { void notifications(asked === 'activer'); return; }
        const shared = sharedMessage(event.nativeEvent.url, data);
        if (shared) { Share.share({ message: shared }).catch(() => setError('Impossible d’ouvrir le partage. Copie le lien.')); return; }
        const phone = phoneRequest(event.nativeEvent.url, data);
        if (phone) { void phoneCalendar(phone); return; }
      } catch { /* Other messages are validated by the account bridge below. */ }
    }
    if (soft(event.nativeEvent.url)) {
      try {
        const data = JSON.parse(event.nativeEvent.data);
        if (data?.type === 'refresh-state' && typeof data.active === 'boolean') {
          cloudRefresh.current = data.active; setPageRefreshing(data.active);
          if (!data.active) setUserRefreshing(false);
          return;
        }
        if (data?.type === 'refresh-notice' && typeof data.message === 'string') {
          setRefreshIssue(data.message); refreshUnreached.current = data.reach === true && !!data.message; return;
        }
      } catch { /* The nonce-bound account bridge validates its own messages. */ }
    }
    const asked = pending.current;
    const reply = takeReply(pending, event.nativeEvent.data, event.nativeEvent.url);
    if (!reply) return;
    // The request cut while the app was away says « unavailable »: not a failure either.
    if (reply.kind === 'unavailable' && checkPaused.current) {
      pending.current = asked;
      if (dropInlineCheck()) { onForeground(); return; }
      pending.current = null;
    }
    const epoch = accountEpoch.current;
    const current = () => { if (epoch !== accountEpoch.current) throw stoppedSync.current; };
    if (watchdog.current) clearTimeout(watchdog.current);
    web.current?.injectJavaScript(acknowledge(reply.task));
    try {
      if (reply.kind === 'login') {
        // After signing in, the routed bridge reads the status again; an action is tapped again (never replayed).
        pending.current = { ...reply.task, pageUrl: undefined, ...(reply.task.kind === 'connections' ? { action: undefined } : {}) };
        inlineSync.current = false;
        setTab('devices'); setShowWeb(true); setUrl(reply.task.url); guard(); return;
      }
      if (reply.kind === 'unavailable') {
        if (reply.task.kind === 'connections') {
          setError('Impossible de vérifier les connexions. Vérifie le réseau puis réessaie.'); finish(); return;
        }
        throw new Error('Impossible de vérifier le compte. Vérifie le réseau puis réessaie.');
      }
      if (!inlineSync.current) setShowWeb(false);
      if (reply.kind === 'connections') {
        const afterRefreshShown = !!afterRefresh.current;
        setConnections(reply.snapshot); setShowWeb(false); setStatus(reply.result || afterRefresh.current);
        afterRefresh.current = '';
        // The server has just answered: a notice that an earlier page refresh did not reach it (« Connexion
        // interrompue ») is stale and would contradict this answer. A provider's error stays (« Détails › »).
        if (refreshUnreached.current) { refreshUnreached.current = false; setRefreshIssue(''); }
        if (pair) confirmAccount(reply.snapshot.user_id === pair.user_id);
        const replaced = !!reply.task.pageUrl && pageAccount.current !== reply.snapshot.user_id;
        if (replaced) {
          // A session may have changed while Settings covered the document.
          // Replace the old account's still-mounted page.
          pageAccount.current = null; accountAsked.current = null; tabLocations.current = {}; webLocation.current = ORIGIN + '/sante';
          documentReady.current = false; loadScreen(webLocation.current);
        }
        restoreSync(); finish();
        if (reply.link && reply.task.action) void signIn(reply.task.action.provider, reply.link);
        else if (reply.task.action?.kind === 'link') setError('La connexion ne peut pas s’ouvrir. Réessaie dans un instant.');
        // Réglages is one page (owner, 2026-12-16: « tout sur la même page »; 2026-12-20: « de sérieux problèmes
        // d'uniformité »): the site's /settings, never a list of the app's own. A connection's or Apple Santé's own
        // screen opens from it (openDetail); a screen already open stays. Apple Santé to confirm (a refused token,
        // another account): its own screen, with its way out.
        else if (!reply.task.action && detailRef.current === null) {
          if (needsReconnect || (pair && reply.snapshot.user_id !== pair.user_id)) openDetail('health');
          else openSettings();
        }
        const wanted = connectAfterCheck.current;
        connectAfterCheck.current = null;
        // the page of another account is being replaced: the sheet opens once the new one is there
        if (wanted && !reply.task.action && replaced) setConnectAsked(wanted);
        else if (wanted && !reply.task.action) {
          const state = reply.snapshot.providers[wanted];
          if (state === 'disconnected' || state === 'reconnect') connectProvider(wanted, reply.snapshot);
        }
        return;
      }
      if (reply.kind === 'pair') {
        const account: Pair = { ...await api('/api/mobile/exchange', 'POST', { code: reply.code, verifier: reply.task.verifier }),
          rotated_at: new Date().toISOString() };
        current();
        await syncExclusively(async () => {
          current();
          await secure.rewrite(KEYS.pair, JSON.stringify(account)); current(); setPair(account); setShowWeb(false); setTab('devices');
          await secure.remove(KEYS.last); current(); setLast('');
          await secure.remove(KEYS.sync); current(); setReport(null);
          seenReceipt.current = { userId: account.user_id, at: '' };
          await resetBackgroundState(account.user_id); current(); setBlock('');
        });
        current();
        setNeedsReconnect(false);
        await upload(account, true);
      } else if (reply.kind === 'check') {
        if (!pair || reply.userId !== pair.user_id) {
          setNeedsReconnect(true); confirmAccount(false);
          // This mismatch intentionally cancelled the old epoch; show its message
          // now, while genuinely late failures remain silent in the catch below.
          fail(new Error('Le compte affiché a changé. Utilise « Connecter » pour confirmer le compte qui recevra tes mesures.'));
          return;
        }
        confirmAccount(true);
        await upload(pair, reply.task.consent, reply.task.ask);
      }
    } catch (e) { if (epoch === accountEpoch.current && e !== stoppedSync.current) fail(e); }
  }
  /** The web session matches the paired account (or not): background sync follows. */
  function confirmAccount(same: boolean) {
    const next: Block = same ? '' : 'mismatch';
    if (same ? !block : block === 'mismatch') return;
    if (!same) cancelAccountWork();
    setBlock(next); void blockBackgroundSync(next).catch(() => {});
  }
  function connectHealth() {
    setDetail('health');
    // No account to confirm for a phone with nothing to read: said first, with the way to install it
    void missing().catch(() => '').then(issue => {
      if (issue) setError(issue);
      else if (!pair || needsReconnect || (connections && connections.user_id !== pair.user_id)) void associate();
      else sync(false, true);
    });
  }
  /** The status of the connections, or one of a connection screen's actions (posted from the loaded document). */
  function refreshConnections(action?: ConnectionAction) {
    const inline = documentReady.current && trusted(documentUrl.current) && !isBridgeUrl(documentUrl.current);
    if (action && !inline) { setError('PaceForge se charge encore. Réessaie dans un instant.'); return; }
    if (!start(true)) return;
    const nonce = random(), target = `${ORIGIN}/mobile/connections?nonce=${nonce}`;
    if (!action) setConnections(null);
    setStatus(!action ? 'Vérification des connexions…' : action.kind === 'sync' ? 'Synchronisation…' :
      action.kind === 'disconnect' ? 'Déconnexion…' : `Ouverture de ${providerNames[action.provider]}…`);
    pending.current = { kind: 'connections', nonce, url: target, ...(action ? { action } : {}),
      ...(inline ? { pageUrl: documentUrl.current } : {}) };
    if (inline) web.current?.injectJavaScript(inlineConnectionsScript(pending.current));
    else setUrl(target);
    guard();
  }
  /** A connection's screen, in the app (owner, 2026-10-17: « tout dans l'application »). */
  function openProvider(provider: Provider) { openDetail(provider); }
  /** A web page's connect link (Réglages' rows, a page's « Connecter Strava »): that connection's screen, and its
   * sign-in sheet at once when it is not linked (as its row in the app's former list did). */
  function connectFromWeb(provider: Provider) {
    // Touched while something else runs, or the page still loads: kept, opened once that is over (« Connecter » did nothing)
    if (lock.current || !ready || !documentReady.current) { setConnectAsked(provider); return; }
    openProvider(provider);
    // a page reached by a web link before Réglages' own check: its state is read first, then the sheet opens
    if (!connections) { connectAfterCheck.current = provider; refreshConnections(); return; }
    const state = connections.providers[provider];
    if (state === 'disconnected' || state === 'reconnect') connectProvider(provider);
  }
  /** A screen of Réglages (a connection, Apple Santé), opened from the site's /settings or a connect link. */
  function openDetail(next: Exclude<DeviceDetail, null>) {
    if (lock.current) return;
    cancelSoftNavigation();
    setShowWeb(false); setTab('devices'); setDetail(next); setError(''); setStatus('');
  }
  /** Back from a screen of Réglages: the one page of Réglages. */
  function selectDetail(next: DeviceDetail) { if (next === null) openTab('devices'); else setDetail(next); }
  /** A sign-in sheet over the app. Garmin only through its official connection: its former login, which asked for
   * the Garmin password, is closed (4 Dec. 2026), and nothing opens while the server does not offer the official one. */
  function connectProvider(provider: Provider, known: Connections | null = connections) {
    if (lock.current) return;
    // Garmin, Polar, Oura, WHOOP, Withings and Wahoo: only while the server offers their official connection to this account
    if (['garmin', 'polar', 'oura', 'whoop', 'withings', 'wahoo'].includes(provider) && !known?.official.includes(provider)) {
      problems.tell({ kind: 'connexion', brand: provider, screen: `/app/${provider}`, message: known
        ? 'Rien ne s’est ouvert : connexion pas proposée à ce compte' : 'Rien ne s’est ouvert : connexions pas encore lues' });
      sendProblems();
      return;
    }
    refreshConnections({ provider, kind: 'link' });
  }
  /** The sheet shares no cookie with the app's WebView: a one-time ticket signs it in (server), and it lives only
   * as long as the sheet. It closes on paceforge://devices with the outcome. */
  async function signIn(provider: Provider, link: string) {
    signingIn.current = true;
    try {
      const outcome = await WebBrowser.openAuthSessionAsync(link, 'paceforge://devices', { preferEphemeralSession: true });
      // closed by the athlete: the server would wait, then report a connection « jamais terminée »
      if (outcome.type !== 'success') web.current?.injectJavaScript(pagePost(JSON.stringify({ kind: 'annule', brand: provider })));
      afterRefresh.current = signInResult(outcome.type === 'success' ? outcome.url : null, provider);
      refreshConnections();
    } catch (e) { fail(e); } finally { signingIn.current = false; }
  }
  /** « Mon agenda »: the sheet, signed in by the ticket of its link; then « Mon agenda » with the outcome in one line. */
  async function signInAgenda(provider: string, link: string) {
    signingIn.current = true;
    try {
      const outcome = await WebBrowser.openAuthSessionAsync(link, agendaScheme, { preferEphemeralSession: true });
      openSettings(agendaReturnUrl(provider, outcome.type === 'success' ? outcome.url : null));
    } catch (e) { fail(e); } finally { signingIn.current = false; }
  }
  /** Signing in without a password: the sheet, then the page finishes it (a form's answer would lead there too). The
   * phone's own Google or Apple account is offered only by a sheet that shares the browser's cookies. */
  async function signInWithoutPassword(method: string, link: string) {
    try {
      const outcome = await WebBrowser.openAuthSessionAsync(link, signInScheme,
        { preferEphemeralSession: method === 'passkey' || method === 'ajouter' });
      const next = signInReturnUrl(method, outcome.type === 'success' ? outcome.url : null);
      if (!next) return;
      if (method === 'ajouter') openSettings(next);
      else web.current?.injectJavaScript(`location.href = ${JSON.stringify(ORIGIN + next)}; true;`);
    } catch { setError('La connexion ne peut pas s’ouvrir. Réessaie dans un instant.'); }
  }
  /** « Mon agenda » › « Calendrier de l’iPhone » (iPhone only): the page asks (connect, refresh, settings); the app
   * reads the phone's calendars and hands the page ONLY busy intervals, which it posts in its own session. A refusal
   * is sent as such: the source reads « À reconnecter » with the way to the settings, never a dead end. */
  async function phoneCalendar(request: PhoneRequest) {
    if (Platform.OS !== 'ios') return;
    if (request.action === 'settings') {
      phoneSettingsOpened.current = true;
      openPhoneSettings().catch(() => setError('Ouvre Réglages › PaceForge › Calendriers pour redonner l’accès.'));
      return;
    }
    if (phoneReading.current) return;
    phoneReading.current = true;
    const connect = request.action === 'connect';
    try {
      const access = await calendarAccess(connect);
      if (access === 'undetermined') return;
      if (access === 'denied') {
        // said once: a refresh of a source already « À reconnecter » sends nothing more
        if (connect || request.state !== 'refused') web.current?.injectJavaScript(phoneSendScript({ refused: true }, connect));
        return;
      }
      const now = new Date();
      const intervals = busyIntervals(await readPhoneEvents(now), now);
      web.current?.injectJavaScript(phoneSendScript({ intervals }, connect || request.state === 'refused'));
    } catch {
      if (connect) setError('Le calendrier de l’iPhone n’a pas pu être lu. Réessaie dans un instant.');
    } finally { phoneReading.current = false; }
  }
  /** Réglages › Notifications: says to the page whether the phone lets them through, after turning them on when asked. */
  const notifications = useEffectEvent(async (on = false) => {
    try {
      if (on) await turnOn();
      const state = await access();
      web.current?.injectJavaScript(accessScript(state));
      const script = state === 'granted' ? pushScript(await pushToken(false), Platform.OS) : null;
      if (script) web.current?.injectJavaScript(script);
    } catch { /* the page keeps what it showed */ }
  });
  const phoneSettingsReturn = useEffectEvent(() => {
    if (!phoneSettingsOpened.current) return;
    phoneSettingsOpened.current = false;
    if (calendarPage(documentUrl.current)) web.current?.injectJavaScript(reloadScript);
  });
  async function disconnect() {
    if (!pair || !start()) return;
    cancelAccountWork();
    const epoch = accountEpoch.current;
    try {
      await syncExclusively(async () => {
        await api('/api/mobile/device', 'DELETE', undefined, pair.token);
        await secure.erase(KEYS.pair); await secure.remove(KEYS.auto); await secure.remove(KEYS.last); await secure.remove(KEYS.sync);
        await disableBackgroundSync().catch(() => {}); await secure.remove(KEYS.background).catch(() => {});
        await secure.remove(KEYS.progress).catch(() => {});
      });
      if (epoch !== accountEpoch.current) return;
      setPair(null); setLast(''); setReport(null); setHealthIssue(''); setNeedsReconnect(false);
      setStatus('Téléphone dissocié. L’historique reçu reste dans ton compte.');
    } catch (e) { if (epoch === accountEpoch.current) fail(e); } finally { if (epoch === accountEpoch.current) finish(); }
  }
  const onForeground = useEffectEvent(() => {
    // Never during a background launch: the screen is not shown, nothing to verify.
    if (AppState.currentState !== 'active' || lock.current || softNavigation.current || !ready) return;
    flushBackgroundRefresh();
    if (tab !== 'devices' && pair && !needsReconnect && documentReady.current && refreshable(documentUrl.current) &&
      (due(report, lastAttempt.current) || (backgroundPending() && Date.now() - lastAttempt.current >= 60000) ||
        (consentNeeded && consentSeen.current))) sync(true);
  });
  // Background sync follows the pairing and the account (no switch since 2026-10-17). Registered from
  // the foreground only (iOS: after the HealthKit permission sheet).
  const wantBackground = !!pair && !needsReconnect && !block && !(connections && pair && connections.user_id !== pair.user_id);
  const reconcile = useEffectEvent(() => {
    if (!ready || AppState.currentState !== 'active') return;
    reconciled.current = true;
    void (wantBackground ? enableBackgroundSync() : disableBackgroundSync()).catch(() => {});
  });
  useEffect(() => {
    const active = () => {
      setWebStarted(true);
      if (!stored.current) void loadStored();
      else void rereadReceipt();
      if (!reconciled.current) reconcile();
      if (checkPaused.current) dropInlineCheck();
      onForeground();
      phoneSettingsReturn();
      // back from the phone's settings: the page says what they are now
      if (trusted(documentUrl.current) && new URL(documentUrl.current).pathname === '/settings') void notifications();
    };
    const subscription = AppState.addEventListener('change', state => {
      if (state === 'active') active();
      else if (state === 'background' && pending.current?.kind === 'check') checkPaused.current = true;
    });
    // Already active before this listener existed (a tap during a HealthKit cold launch):
    // no change event will come, and the WebView would stay unmounted.
    if (AppState.currentState === 'active') active();
    return () => subscription.remove();
  }, []);
  useEffect(() => { reconcile(); }, [ready, wantBackground]);
  useEffect(() => { flushBackgroundRefresh(); }, [tab, showWeb, busy, pageRefreshing, ready, block]);
  useEffect(() => {
    if (ready) onForeground();
  }, [ready, tab]);

  // A page's « Connecter » tapped while the app was busy (connectFromWeb)
  const openAskedConnection = useEffectEvent(() => {
    if (!connectAsked || lock.current || !documentReady.current) return;
    setConnectAsked(null); connectFromWeb(connectAsked);
  });
  useEffect(() => { if (connectAsked && !busy && !leaving && !pageLoading && ready) openAskedConnection(); }, [connectAsked, busy, leaving, pageLoading, ready]);

  // The page's Réglages icon tapped during a sync (a few seconds after opening): it opens once the sync is over
  const openAskedSettings = useEffectEvent(() => { if (settingsAsked) openTab('devices'); });
  useEffect(() => { if (settingsAsked && !busy && !leaving && ready) openAskedSettings(); }, [settingsAsked, busy, leaving, ready]);

  function openTab(next: Tab) {
    setSettingsAsked(false); setConnectAsked(null);
    if (pending.current?.kind === 'connections' && pending.current.pageUrl) {
      // This read has no side effects. A slow connection must not trap the user
      // in Settings, and a late reply must not navigate them back to it.
      finish();
    }
    if (lock.current && (!inlineSync.current || pending.current || next === 'devices')) return;
    if (loadError && next === tab && next !== 'devices') {
      // its page could not be shown: the active tab again opens the tab's own page, not the address that failed
      delete tabLocations.current[next];
      loadScreen(ORIGIN + destinations[next]);
      return;
    }
    if (next === tab && next !== 'devices' && !isBridgeUrl(documentUrl.current)) {
      // the active tab again: the top of its page, or back to it from a page opened from it
      if (documentReady.current && !softNavigation.current && !nextNavigation.current) web.current?.injectJavaScript(tabAgainScript(destinations[next]));
      return;
    }
    afterSave(() => {
      setTab(next); setShowWeb(false); setDetail(null); setError(''); setStatus('');
      if (next !== 'devices') loadScreen(tabLocations.current[next] || ORIGIN + destinations[next]);
      else refreshConnections();
    });
  }
  function afterSave(go: () => void) {
    if (nextNavigation.current) return;
    const cancelledReading = softNavigation.current || cancelledReadingContext.current;
    const cancelledReadingNavigation = cancelSoftNavigation() || cancelledReading !== null;
    retryNavigation.current = null; setError('');
    if (!webVisible || (!documentReady.current && !cancelledReadingNavigation) || isBridgeUrl(documentUrl.current)) { go(); return; }
    const nonce = random();
    const timer = setTimeout(() => {
      nextNavigation.current = null; setLeaving(false);
      retryNavigation.current = go;
      setError('La sauvegarde prend trop de temps. Vérifie ta connexion, puis réessaie.');
    }, 20000);
    nextNavigation.current = { nonce, from: documentUrl.current, go, timer,
      ...(cancelledReading ? { cancelledReading: { from: cancelledReading.from, target: cancelledReading.target } } : {}) }; setLeaving(true);
    web.current?.injectJavaScript(prepareNavigationScript(nonce));
  }
  function openHealth() {
    if (lock.current) return;
    afterSave(() => { setTab('devices'); setShowWeb(false); setDetail('health'); setError(''); setStatus(''); });
  }
  /** A page of Réglages, read afresh each time (a connection's state may have changed on its screen): the same
   * source twice would load nothing, a page kept would be the former one. */
  function openSettings(path = '/settings') {
    cancelSoftNavigation(); setTab('devices');
    const target = new URL(ORIGIN + path);
    target.searchParams.set('app_nav', `${Date.now()}-${++navigationId.current}`);
    suppressReadingNavigation.current = false;
    if (documentReady.current && soft(documentUrl.current)) web.current?.injectJavaScript('window.paceforgeTabs?.invalidate?.(); true;');
    // the page of before stays covered until Réglages is there
    if (changeInPlace(target.href)) setPageLoading(true); else loadFullScreen(target.href);
    setShowWeb(true);
  }
  /** The consent to health data is given on Santé (its card, above the rings): the Santé tab, at /sante. */
  function openConsent() {
    const kept = tabLocations.current.health;
    if (!kept || new URL(kept).pathname !== '/sante') tabLocations.current.health = ORIGIN + '/sante';
    openTab('health');
  }
  function openSyncDetails() {
    if (healthIssue && !refreshIssue && pair && !needsReconnect) {
      cancelSoftNavigation();
      // The phone receipt is local: reading it needs neither a connection check
      // nor another bridge navigation, especially after a network failure.
      setTab('devices'); setShowWeb(false); setDetail('health'); setStatus(''); setError('');
    } else openTab('devices');
  }
  /** The proxy answered in the site's place: asked again every two seconds, a minute at most. False: to be said. */
  function waitForServer(code: number) {
    if (![502, 503, 504].includes(code) || pending.current) return false;
    const now = Date.now();
    if (!serverAway.current) serverAway.current = now;
    if (now - serverAway.current > 60000) return false;
    pageLoadFailed.current = true; documentReady.current = false; setPageLoading(true);
    if (askAgain.current) clearTimeout(askAgain.current);
    askAgain.current = setTimeout(() => { askAgain.current = null; reloadFailed(); }, 2000);
    return true;
  }
  function reloadFailed() { setLoadError(''); recoveringProcess.current = true; web.current?.reload(); }
  function pageFailed(message: string) {
    serverAway.current = 0;
    pageLoadFailed.current = true; setPageLoading(false);
    documentReady.current = false;
    if (pending.current) fail(new Error(message));
    else setLoadError(message);
  }
  const webVisible = tab !== 'devices' || showWeb;
  const onSettings = pagePath === '/settings';  // Réglages' own page: no way « back » to it
  // Réglages before its page (/settings) is shown: a loader while the account is checked, never a list of the
  // app's own (owner, 2026-12-20); a check that failed says so, with « Réessayer ».
  const settingsPending = tab === 'devices' && !showWeb && detail === null;
  const openingSettings = settingsPending && busy;
  const concealBridge = bridgeDocument && pending.current?.kind !== 'pair';
  const concealLoading = pageLoading && pending.current === null;
  const checkingConnectionsInline = pending.current?.kind === 'connections' && !!pending.current.pageUrl;
  const navigationLocked = leaving || (busy && !checkingConnectionsInline && (!inlineSync.current || pending.current !== null));
  // Refused without the consent to health data: a state kept with the receipt (background runs included) until a
  // run is not refused. Santé asks for the consent itself (its card, the consent page); elsewhere one way there.
  const consentNeeded = !!pair && !needsReconnect && report?.userId === pair.user_id && !!report.consent;
  const consentNotice = consentNeeded && tab !== 'health' && !retryNavigation.current ? consentIssue(report) : '';
  const visibleIssue = retryNavigation.current ? error : [consentNeeded ? consentNotice : healthIssue, refreshIssue].filter(Boolean).join('\n') || error;
  const night = dark;
  const textScaleScript = presentationScript(fontScale, Platform.OS === 'ios' ? 'Apple Santé' : 'Health Connect');
  // What the shell can do, said to the pages; the iPhone's calendar only where EventKit reads it (iPhone)
  const shellScript = appShellScript + (Platform.OS === 'ios' ? phoneCalendarShellScript : '');
  return <DeviceTheme.Provider value={dark}><SafeAreaView style={[styles.root, night && styles.darkSurface]}>
    <PageStatusBar dark={night} />
    {webVisible && refreshable(webLocation.current) && userRefreshing && (busy || pageRefreshing) ? <View style={[styles.syncStatus, night && styles.darkSurface]} accessibilityLiveRegion="polite">
      <ActivityIndicator size="small" color={night ? '#a6a6ad' : '#63636a'} /><Text style={[styles.syncText, night && styles.darkMuted]}>Actualisation…</Text>
    </View> : null}
    {webVisible && visibleIssue && !busy && !leaving && !pageRefreshing ? <Pressable style={[styles.syncNotice, night && styles.darkSurface]} accessibilityRole="button"
      accessibilityLabel={`${visibleIssue} ${retryNavigation.current ? 'Réessayer la sauvegarde.' : consentNotice ? 'Ouvrir Santé.' : 'Ouvrir les connexions.'}`}
      onPress={() => retryNavigation.current ? afterSave(retryNavigation.current) : consentNotice ? openConsent() : openSyncDetails()}><Text style={[styles.syncText, night && styles.darkMuted]}>{visibleIssue}</Text><Text style={[styles.noticeLink, night && styles.darkAccent]}>{retryNavigation.current ? 'Réessayer' : consentNotice ? 'Ouvrir Santé' : 'Détails ›'}</Text></Pressable> : null}
    <View style={styles.content}>
    {openingSettings && <Skeleton tab="devices" label="Chargement des réglages" />}
    {tab === 'devices' && !showWeb && !openingSettings && <DevicesScreen detail={detail} select={selectDetail} pair={pair} last={last} report={report}
      busy={busy} ready={ready} status={status} error={error || (detail === 'health' ? '' : visibleIssue)} connections={connections} needsReconnect={needsReconnect}
      connectHealth={connectHealth} sync={() => sync(false, false, false, true)} disconnect={disconnect}
      connect={connectProvider} act={refreshConnections} retry={() => openTab('devices')} openConsent={openConsent} />}
    {webVisible && loadError ? <View style={styles.unavailable}>
      <Text accessibilityRole="header" style={[styles.brand, night && styles.darkInk]}>Écran indisponible</Text>
      <Text style={[styles.syncText, night && styles.darkMuted]}>{loadError}</Text>
      <Button text="Réessayer" onPress={reloadFailed} />
      <Button text="Réglages" onPress={() => openTab('devices')} secondary />
    </View> : webVisible && (concealBridge || concealLoading) ? <Skeleton tab={tab} label="Chargement de PaceForge" /> : null}
    <View style={[styles.web, (!webVisible || concealBridge || concealLoading || !!loadError) && styles.hidden]} pointerEvents={webVisible && !concealBridge && !concealLoading && !loadError ? 'auto' : 'none'} accessibilityElementsHidden={!webVisible || concealBridge || concealLoading || !!loadError} importantForAccessibility={webVisible && !concealBridge && !concealLoading && !loadError ? 'auto' : 'no-hide-descendants'}>
      {showWeb && !onSettings && !pageBack && <Button text="Retour aux réglages" disabled={busy && !pending.current} onPress={() => { if (pending.current) { web.current?.stopLoading(); restoreSync(); finish(); setShowWeb(false); setTab('devices'); setDetail(null); setStatus(''); } else openTab('devices'); }} secondary />}
      {webStarted && <WebView ref={web} source={{ uri: url }} style={[styles.web, night && styles.darkWeb]} refreshControlLightMode={night} sharedCookiesEnabled thirdPartyCookiesEnabled={false}
        pullToRefreshEnabled={Platform.OS === 'ios' && webVisible && !concealBridge && (refreshable(documentUrl.current) || reloadable(documentUrl.current)) && !busy && !pageRefreshing}
        bounces decelerationRate={Platform.OS === 'ios' ? 'normal' : undefined} automaticallyAdjustContentInsets={false} contentInsetAdjustmentBehavior="never"
        injectedJavaScriptBeforeContentLoaded={shellScript + textScaleScript} injectedJavaScript={shellScript + textScaleScript}
        // the coach's call (static/js/coach-call.js): it rings and speaks as soon as it opens, and the microphone asked
        // for by PaceForge's own page is not asked for a second time by the web view
        allowsInlineMediaPlayback mediaPlaybackRequiresUserAction={false} mediaCapturePermissionGrantType="grantIfSameHostElsePrompt"
        originWhitelist={['https://*', 'paceforge://*', calendarOrigin]} mixedContentMode="never" allowFileAccess={false} setSupportMultipleWindows
        applicationNameForUserAgent={userAgent()} onMessage={message} onError={event => {
          problems.tell({ kind: 'reseau', message: `Page non chargée : ${event.nativeEvent.description || event.nativeEvent.code}`, screen: new URL(screenUrl(event.nativeEvent.url)).pathname });
          pageFailed('Cet écran nécessite une connexion. Tes données déjà enregistrées restent conservées. Réessaie lorsque le réseau revient.');
        }}
        onLoadStart={event => {
          // Android says a page that took another's place in the same document as a load begun and already over
          // The iPhone says every document's load begun that way too (it tells no page changed in place here): the
          // page that loads whole, by itself, the screen a change in place was slow to bring (Réglages, over 20 s) is a
          // document. Taken for a change in place, the first one stayed waited for ever, and « Connecter » then
          // answered « PaceForge se charge encore » (iPhone walk, 25 Dec 2026)
          const tookOver = Platform.OS === 'ios' && !!softNavigation.current && sameScreen(event.nativeEvent.url, softNavigation.current.target);
          if (!tookOver && event.nativeEvent.loading === false && documentReady.current && soft(event.nativeEvent.url) && soft(documentUrl.current)) return;
          dropInlineCheck();  // the script that asked goes with its page
          if (askAgain.current) { clearTimeout(askAgain.current); askAgain.current = null; }
          pageKnowsBack.current = false; setPageBack(false);
          frameLoading.current = true; cancelledReadingContext.current = null; softNavigation.current = null; setPageLoading(true); documentReady.current = false; pageLoadFailed.current = false; setLoadError('');
          if (nextNavigation.current) { clearTimeout(nextNavigation.current.timer); nextNavigation.current = null; setLeaving(false); }
          if (retryNavigation.current) { retryNavigation.current = null; setError(''); }
          // Android says a page changed in place as a load begun, often with no end to come: the document itself says
          // whether it is there. Without it Réglages could stay on its loader for ever.
          if (Platform.OS === 'android' && soft(event.nativeEvent.url)) {
            shownAsked.current = random(); web.current?.injectJavaScript(pageShownScript(shownAsked.current));
          }
        }}
        onLoadEnd={event => { shownAsked.current = null; endedUrl.current = event.nativeEvent.url; pageLoaded(event.nativeEvent.url); }}
        onContentProcessDidTerminate={() => {
          // iOS often ends the page of an app put away: the page comes back, and its check is asked again
          dropInlineCheck();
          if (pending.current) fail(new Error('La vérification a été interrompue. Réessaie la synchronisation.'));
          else { recoveringProcess.current = true; web.current?.reload(); }
        }}
        onHttpError={event => { if ([url, documentUrl.current].includes(event.nativeEvent.url) && !waitForServer(event.nativeEvent.statusCode)) pageFailed(`PaceForge ne répond pas pour le moment (${event.nativeEvent.statusCode}). Réessaie dans quelques instants.`); }}
        onShouldStartLoadWithRequest={request => {
          if (trusted(request.url)) {
            // A real top-level request can intentionally leave Settings. A
            // delayed pushState callback cannot clear this cancellation guard.
            if (request.isTopFrame !== false && soft(request.url)) suppressReadingNavigation.current = false;
            if (isBridgeUrl(request.url) && (!pending.current || (pending.current.kind !== 'pair' && pending.current.pageUrl))) return false;
            if (request.navigationType === 'reload' && request.isTopFrame !== false && (refreshable(request.url) || reloadable(request.url))) {
              if (recoveringProcess.current) recoveringProcess.current = false;
              else { if (refreshable(request.url)) refresh(); else reloadPage(); return false; }
            }
            // « Mon agenda »'s Google Agenda or Outlook: its sign-in in the system's sheet (Google refuses a WebView).
            const agenda = agendaSheetUrl(request.url);
            if (agenda) { void signInAgenda(agenda.provider, agenda.url); return false; }
            // Signing in without a password, or making a passkey: the same sheet.
            const signingIn = signInSheetUrl(request.url);
            if (signingIn) { void signInWithoutPassword(signingIn.method, signingIn.url); return false; }
            const path = new URL(request.url).pathname;
            if (path === '/auth/logout') leaveSession();
            // Réglages' Apple Santé row: its screen in the app (pairing, sync, disconnect)
            if (path === '/mobile/devices') { openDetail('health'); if (!pair || needsReconnect) connectHealth(); return false; }
            if (['/auth/strava', '/coros/connect', '/setup'].includes(path)) {
              // A connect link of a web page: the app's screen of that connection (its sheet signs in).
              connectFromWeb(path === '/coros/connect' ? 'coros' : 'strava');
              return false;
            }
            // Réglages' « Connecter » of an official connection: the app's screen, its sheet signs in.
            const official = /^\/connect\/(coros|garmin|polar|oura|whoop|withings|wahoo)$/.exec(path);
            if (official) { connectFromWeb(official[1] as Provider); return false; }
            return true;
          }
          // « Plans hors connexion » is gone: a page cached before its links left opens nothing
          if (request.url.startsWith('paceforge://offline')) return false;
          // before the app is ready, reading the connections cannot start: Réglages opened then showed only « Réessayer »
          // (owner's capture, 25 Dec 2026). Remembered, opened once that is over. A refresh behind (up to two minutes)
          // no longer holds it (start's overRefresh)
          if (request.url === 'paceforge://devices') { if (busy || leaving || !ready) setSettingsAsked(true); else openTab('devices'); return false; }
          if (request.url === 'paceforge://health') { openHealth(); return false; }
          // Coaching › « S’abonner au calendrier »: the system's calendar app takes the feed and offers the subscription.
          const feed = calendarFeedUrl(request.url);
          if (feed) { Linking.openURL(feed).catch(() => setError('Aucune app de calendrier n’a pris ce lien. Copie l’adresse du calendrier pour t’abonner.')); return false; }
          if (request.url.startsWith('https://')) Linking.openURL(request.url).catch(() => setError('Impossible d’ouvrir ce lien.'));
          return false;
        }}
        onNavigationStateChange={pageMoved}
      />}
    </View>
    </View>
    <View style={[styles.tabs, night && styles.darkSurface]}>
      {tabs.map(([key, label]) => <Pressable key={key} accessibilityRole="tab" accessibilityState={{ selected: tab === key, disabled: navigationLocked }} disabled={navigationLocked}
        accessibilityActions={tab === key && (refreshable(webLocation.current) || reloadable(webLocation.current)) ? [{ name: 'refresh', label: 'Actualiser les données' }] : []}
        onAccessibilityAction={event => { if (event.nativeEvent.actionName !== 'refresh') return; if (reloadable(webLocation.current)) reloadPage(); else refresh(); }}
        onPress={() => openTab(key)} style={[styles.tab, tab === key && styles.active, night && tab === key && styles.darkActive]}><Image source={tabIcons[key]} style={[styles.tabIcon, { tintColor: tab === key ? (night ? '#5cc3d1' : '#0b5f6e') : (night ? '#a6a6ad' : '#63636a') }]} accessible={false} /><Text numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.8} style={[styles.tabText, night && styles.darkMuted, tab === key && styles.activeText, night && tab === key && styles.darkAccent]}>{label}</Text></Pressable>)}
    </View>
  </SafeAreaView></DeviceTheme.Provider>;
}
export default function App() { return <SafeAreaProvider><Companion /></SafeAreaProvider>; }
const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#fff' },
  brand: { color: '#0b1a1f', fontSize: 21, fontWeight: '700', letterSpacing: -0.65 },
  syncStatus: { minHeight: 32, paddingHorizontal: 20, paddingVertical: 5, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#fff' },
  syncText: { color: '#63636a', fontSize: 12, lineHeight: 18, flexShrink: 1 },
  syncNotice: { minHeight: 44, paddingHorizontal: 20, paddingVertical: 8, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, backgroundColor: '#f2f6f7' },
  noticeLink: { color: '#0b5f6e', fontSize: 12, fontWeight: '600' },
  content: { flex: 1 }, web: { flex: 1 }, hidden: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, opacity: 0 },
  unavailable: { flex: 1, padding: 24, justifyContent: 'center', gap: 16 },
  tabs: { flexDirection: 'row', paddingHorizontal: 8, gap: 4, backgroundColor: '#fff', borderTopWidth: StyleSheet.hairlineWidth, borderColor: '#e4ebed' },
  tab: { flex: 1, alignItems: 'center', gap: 3, paddingTop: 7, paddingBottom: 7, borderTopWidth: 2, borderTopColor: 'transparent' }, tabIcon: { width: 24, height: 24 }, active: { borderTopColor: '#0b5f6e' },
  tabText: { fontSize: 12, textAlign: 'center', color: '#63636a', fontWeight: '500' }, activeText: { color: '#0b5f6e', fontWeight: '700' },
  // what shows above a page pulled down: the WebView's own background, white unless told (owner's capture, 2026-12-24)
  darkWeb: { backgroundColor: '#0e0e10' },
  darkSurface: { backgroundColor: '#0e0e10', borderColor: '#2c2c31' }, darkInk: { color: '#f4f4f6' },
  darkMuted: { color: '#a6a6ad' }, darkAccent: { color: '#5cc3d1' }, darkActive: { borderTopColor: '#5cc3d1' },
});
