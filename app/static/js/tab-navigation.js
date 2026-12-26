/* One document for the whole signed-in site (owner, 25 Dec 2026: « Uniformise toute lapp pour que ce soit fluide »;
   docs/navigation.md › « Sans rechargement »).
   - A link, a tab, « Retour », a form: the next page is fetched and takes the place of #main-content. The page shown
     stays until the next one is there, under a thin bar when the answer takes time; never a blank screen.
   - A page left stays alive, out of the document (its folds, its open session, its charts, its scroll): coming back
     shows it at once, then asks the server quietly and replaces it only when something changed.
   - A page not kept that takes time (300 ms): its shape in grey over the page shown, until it is there.
   - A change made anywhere (a form, a session moved, a plan saved) makes every page kept out of date: it is read again
     before it is shown, at the place it was left.
   - The other tabs are fetched once the page is idle.
   Everything lives in this document's memory, never in browser storage: another account, an expired session, a new
   version of the site or a new day drop it. A page left out (OUT) or an app that does not know this (installed before
   the flag paceforgeNativeSoft: Santé and the activities only) loads a whole document, as before. */
(function () {
  'use strict';
  if (window.paceforgeTabs) return;
  window.pfSend = function (form) { form.submit(); };   // until the end of this file, and where it does not apply
  var first = document.getElementById('main-content'), scopes = window.pfScope;
  if (!first?.dataset.account || !scopes) return;
  var account = first.dataset.account, build = first.dataset.build;
  function everywhere() { return !window.ReactNativeWebView || !!window.paceforgeNativeSoft; }
  var READING = ['/sante', '/activities'];
  var IN = /^\/(sante|activities|coaching|simulator|settings)(\/|$)|^\/activity\/\d+$/;
  // a consent, a sign-in, a file, a page to print, the chat's own page: whole documents
  var OUT = /^\/sante\/consentement|^\/coaching\/(cal|agenda|discussion)(\/|$)|\/print$|^\/settings\/export/;
  // what a form may post in place: its answer is one of these pages (never a sign-in, an account closed, a data erased)
  var POST = /^\/coaching\/(?!discussion)|^\/sante\/(lactate|muscles)(\/|$)|^\/settings(\/(notifications|plan-ai|coros\/workouts))?$/;
  var KEEP = 8, SHOWN_MS = 30 * 60000, QUIET_MS = 15000, AHEAD_MS = 5 * 60000, BAR_MS = 120, DEPLOY_MS = 45000, MAX_CHARS = 2000000;
  // the grey drawing of the page asked for: not before the wait is felt, and once shown long enough to be seen (no blink)
  var SKEL_MS = 300, SKEL_MIN_MS = 300;
  var kept = new Map(), generation = 0, revision = 0, day = new Date().toDateString();
  var controller = null, bar = null, barTimer = null, early = null, touched = false, lastRead = Date.now();
  var skel = null, skelTimer = null, skelAt = 0;
  // the page shown: its address, the HTML it came from, the bars around it, its scripts still running
  var mounted = location.href, source = null, changed = false, shell = frame(document), running = 0;

  // ── addresses ──
  function url(href) { return new URL(href, location.href); }
  function canonical(href) { var u = url(href); u.searchParams.delete('app_nav'); return u.pathname + u.search; }
  function path(href) { return url(href).pathname; }
  function eligible(href) {
    try {
      var u = url(href);
      return u.origin === location.origin && (READING.includes(u.pathname) || (everywhere() && IN.test(u.pathname) && !OUT.test(u.pathname)));
    } catch (_) { return false; }
  }
  // a race's plan holds a map, timers and a save under way: closed when it is left, read again on a return
  function closing(href) { return /^\/simulator\/routes\//.test(path(href)); }
  // a tab's own page, or one the app opens again: shown where it was left. Any other link opens its page from the top
  function tab(href) { var u = url(href); return ['/sante', '/coaching', '/activities', '/simulator'].includes(u.pathname) && u.searchParams.get('refaire') !== '1'; }
  function screen(href) { var u = url(href); return u.pathname + (u.searchParams.get('refaire') === '1' ? '?refaire' : ''); }
  function main() { return document.getElementById('main-content'); }

  // ── the history: where each entry of this document is ──
  var trail = [], at = (history.state && history.state.pfAt) || 0;
  trail[at] = location.href;
  ['pushState', 'replaceState'].forEach(function (name) {
    var real = history[name];
    history[name] = function (state, title, href) {
      if (name === 'pushState') { at++; trail.length = at; }
      real.call(history, Object.assign({}, state, { pfAt: at }), title, href);
      trail[at] = mounted = location.href;
    };
  });
  if (!history.state || history.state.pfAt === undefined) history.replaceState(history.state, '');

  // ── what is kept ──
  function invalidate() { kept.forEach(function (e) { e.stale = true; }); revision++; early = null; }
  function forget(e) {
    if (!e.main) return;
    window.PFViz?.dispose(e.main);
    if (window.htmx && !e.main.parentNode) document.createElement('div').appendChild(e.main);   // htmx takes it out of something
    if (window.htmx) window.htmx.remove(e.main);
    e.main.removeAttribute('id');
  }
  function drop() { kept.forEach(forget); kept.clear(); revision++; early = null; }
  function cancel() { generation++; controller?.abort(); progress(false); }
  function clear() { drop(); cancel(); }
  function keep(key, e) {
    kept.delete(key); kept.set(key, e);
    while (kept.size > KEEP) { var old = kept.keys().next().value; forget(kept.get(old)); kept.delete(old); }
  }
  function html(node) { return node ? node.outerHTML : ''; }
  function sourceOf(doc) { return html(doc.getElementById('main-content')) + html(doc.getElementById('page-scripts')); }
  // the page shown leaves the document, alive
  function stash() {
    var old = main();
    document.dispatchEvent(new CustomEvent('pf:leave'));
    var root = document.documentElement, e = { state: window.PFPageState?.remember(), title: document.title, at: lastRead, source: source,
      sheet: root.classList.contains('pf-sheet-open'), scope: scopes.now, touched: touched, frame: shell, stale: running > 0, scrolls: [] };
    // what scrolls inside the page loses its place out of the document
    old.querySelectorAll('*').forEach(function (el) { if (el.scrollTop || el.scrollLeft) e.scrolls.push([el, el.scrollTop, el.scrollLeft]); });
    root.classList.remove('pf-sheet-open', 'pf-sliding');
    document.body.style.overflow = '';
    old.style.transform = old.style.transition = old.style.boxShadow = '';
    scopes.suspend(e.scope);
    if (closing(mounted)) {
      try { window._sim?._cleanup?.(); } catch (_) {}
      try { window._bikeMap?.remove(); window._bikeProfile?.destroy(); } catch (_) {}
      window._bikeMap = window._bikeProfile = null; delete window.paceforgeBeforeLeave;
    }
    // one that waits for the server by itself (a sync, a first answer) starts again from its markup, not half-way
    if (closing(mounted) || old.querySelector('[hx-trigger*="every"], [hx-trigger*="load"]')) {
      var size = old.outerHTML.length;
      e.stale = closing(mounted) || size > MAX_CHARS;
      if (!e.stale) { e.main = old.cloneNode(true); e.scripts = document.getElementById('page-scripts')?.cloneNode(true); e.scope = null; }
      window.PFViz?.dispose(old);
      if (window.htmx) window.htmx.remove(old); else old.remove();
      old.removeAttribute('id');
    } else { old.remove(); e.main = old; e.scripts = document.getElementById('page-scripts'); }
    keep(canonical(mounted), e);
  }

  // ── the wait: the page shown stays; a thin bar once it lasts ──
  function progress(active, target) {
    clearTimeout(barTimer); clearTimeout(skelTimer);
    main()?.setAttribute('aria-busy', String(!!active));
    if (!active) { bar?.remove(); bar = null; if (skel) { skel.remove(); skel = null; around(shell); } main()?.removeAttribute('aria-busy'); return; }
    // another page asked for: its shape in grey over the one shown, once the wait lasts (docs/navigation.md › « L’attente »)
    if (target && !skel && path(target) !== path(mounted)) skelTimer = setTimeout(function () { draw(target); }, SKEL_MS);
    if (bar) return;
    barTimer = setTimeout(function () {
      bar = document.createElement('div'); bar.className = 'pf-page-bar'; bar.setAttribute('role', 'status');
      var said = document.createElement('span'); said.className = 'sr-only'; bar.appendChild(said);
      document.body.appendChild(bar);
      setTimeout(function () { said.textContent = 'Chargement…'; }, 0);
    }, BAR_MS);
  }
  // what each page looks like before it is there: its back link, its title, its blocks
  var SHAPES = [
    [/^\/sante$/, 'col', ['h1', 'rings', 'card', 'card', 'card']],
    [/^\/(coaching|activities)$/, '', ['h1', 'week', 'list4', 'card']],
    [/^\/simulator$/, '', ['h1', 'card', 'list4']],
    [/^\/simulator\/routes\//, '', ['back', 'h1', 'tall', 'tiles', 'list4']],
    [/^\/activity\//, '', ['back', 'h1', 'tiles', 'tall', 'card']],
    [/^\/settings$/, 'col', ['h1', 'low', 'list4', 'list4']],
    [/./, 'col', ['back', 'h1', 'card', 'list4']],
  ];
  function block(kind) {
    var el = document.createElement('div'), many = { rings: 3, week: 7, tiles: 3 }[kind], rows = /^list(\d)$/.exec(kind);
    if (many || rows) {
      el.className = rows ? 'pf-skel-list' : 'pf-skel-' + kind;
      for (var i = 0; i < (many || +rows[1]); i++) el.appendChild(document.createElement('div')).className = rows ? 'pf-skel-row' : 'pf-skel-b';
    } else el.className = 'pf-skel-b ' + ({ back: 'pf-skel-back', h1: 'pf-skel-h1', card: 'pf-skel-card', tall: 'pf-skel-card is-tall', low: 'pf-skel-card is-low' })[kind];
    return el;
  }
  function draw(target) {
    if (skel || document.querySelector('.pf-chat-open')) return;
    var shape = SHAPES.find(function (s) { return s[0].test(path(target)); }), top = document.querySelector('.pf-top');
    skel = document.createElement('div'); skel.className = 'pf-skel'; skel.setAttribute('aria-hidden', 'true');
    skel.style.top = Math.max(0, top ? top.getBoundingClientRect().bottom : 0) + 'px';
    var box = skel.appendChild(document.createElement('div'));
    box.className = 'pf-wrap pf-page pf-skel-in' + (shape[1] ? ' is-col' : '');
    shape[2].forEach(function (kind) { box.appendChild(block(kind)); });
    document.body.appendChild(skel); skelAt = Date.now();
    // its tab lit with it, when it is a tab's own page; the page that comes (or the one that stays) has the last word
    var tabs = Array.prototype.filter.call(document.querySelectorAll('.pf-nav a, .pf-tabbar a'), function (a) { return path(a.href) === path(target); });
    if (tabs.length) document.querySelectorAll('.pf-nav a, .pf-tabbar a').forEach(function (a) {
      if (tabs.includes(a)) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
  }
  // a drawing just shown stays the time to be seen: the page a moment later, never a flash of grey
  function seen() {
    var left = skel ? SKEL_MIN_MS - (Date.now() - skelAt) : 0;
    return left > 0 ? new Promise(function (next) { setTimeout(next, left); }) : Promise.resolve();
  }
  function notify(nonce, href, status) {
    if (nonce) window.ReactNativeWebView?.postMessage(JSON.stringify({ type: 'tab-navigation', nonce: nonce, url: href, page_url: location.href, status: status }));
  }
  function rememberLocation() {
    if (eligible(location.href)) window.ReactNativeWebView?.postMessage(JSON.stringify({ type: 'tab-location', url: location.href, page_url: location.href }));
  }

  // ── a page put in place ──
  // the bars around it, as the server drew them for this page
  function around(doc) {
    ['.pf-nav a', '.pf-tabbar a'].forEach(function (all) {
      var next = doc.querySelectorAll(all);
      document.querySelectorAll(all).forEach(function (a, i) {
        if (next[i] && next[i].hasAttribute('aria-current')) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
      });
    });
    var chat = document.getElementById('chat-button'), asked = doc.getElementById('chat-button');
    if (chat) { chat.hidden = !asked || asked.hidden; if (asked) chat.setAttribute('href', asked.getAttribute('href')); }
    else if (asked) {
      document.body.appendChild(document.importNode(asked, true));
      var file = doc.querySelector('script[src*="chat-button"]');
      if (file) void load(file, null);
    }
  }
  function frame(doc) {   // the same, kept with the page
    var f = document.implementation.createHTMLDocument('');
    ['.pf-nav', '.pf-tabbar', '#chat-button', 'script[src*="chat-button"]'].forEach(function (s) { var el = doc.querySelector(s); if (el) f.body.appendChild(f.importNode(el, true)); });
    return f;
  }
  function name(src) { return new URL(src, location.href).pathname; }
  function load(node, scope) {
    return new Promise(function (done) {
      var s = document.createElement(node.tagName);
      Array.prototype.forEach.call(node.attributes, function (a) { s.setAttribute(a.name, a.value); });
      s.async = false; s.pfScope = scope; s.onload = s.onerror = done;
      if (node.tagName === 'SCRIPT' && scope) { node.replaceWith(s); if (!s.isConnected) done(); } else document.head.appendChild(s);
    });
  }
  // the files this page needs that the document does not have yet: the charts', the map's
  async function files(doc) {
    var have = {};
    document.querySelectorAll('script[src], link[rel="stylesheet"]').forEach(function (n) { have[name(n.src || n.href)] = true; });
    var wanted = Array.prototype.filter.call(doc.querySelectorAll('head link[rel="stylesheet"], script[src]'), function (n) {
      var src = name(n.getAttribute('src') || n.getAttribute('href'));
      return !have[src] && !/chat-button/.test(src) && (have[src] = true) && (!scopes.page(n) || scopes.lib.test(src));
    });
    await Promise.all(wanted.map(function (n) { return load(n, null); }));
  }
  // the page's own scripts, which run each time it is drawn; those of a file run after the others, in order
  function run(next, scripts, scope) {
    var later = [];
    running++;
    [next, scripts].forEach(function (box) {
      box?.querySelectorAll('script').forEach(function (old) {
        if (old.type && !/javascript|module/.test(old.type)) return;
        if (old.src || old.getAttribute('src')) { later.push(old); return; }
        var s = document.createElement('script');
        s.textContent = old.textContent; s.pfScope = scope;
        old.replaceWith(s);
      });
    });
    var end = Promise.resolve();
    later.forEach(function (old) {
      var src = name(old.getAttribute('src'));
      if (!scopes.lib.test(src)) end = end.then(function () { return load(old, scope); });
    });
    if (next.querySelector('#simulator-root')) window.pfPlan?.boot();
    return end.finally(function () { running--; });
  }
  function place(e) {
    var bottom = document.querySelector('.pf-tabbar');
    document.body.insertBefore(e.main, bottom || null);
    var box = document.getElementById('page-scripts');
    if (e.scripts && box !== e.scripts) { if (box) box.replaceWith(e.scripts); else document.body.appendChild(e.scripts); }
    else if (!e.scripts && box) box.replaceChildren();
  }
  // `how`: push | replace | none (the browser already moved: its back, its forward)
  function mount(e, target, how) {
    var live = !!e.scope, old = main(), left = e.state;
    if (left && !(how === 'none' || e.here || tab(target) || back === canonical(target) || url(target).searchParams.has('app_nav'))) left = null;
    if (old) stash();
    if (how === 'push') history.pushState(null, '', target);
    else if (how === 'replace') history.replaceState(null, '', target);
    mounted = location.href; source = e.source || null; lastRead = e.at; shell = e.frame || shell; touched = live && e.touched; changed = false;
    document.title = e.title || document.title;
    e.main.removeAttribute('aria-busy');
    place(e); progress(false);
    around(shell);
    window.paceforgeConfigurePage?.();
    if (live) {
      if (e.sheet) document.documentElement.classList.add('pf-sheet-open');
      scopes.now = e.scope; scopes.resume(e.scope);
    } else {
      scopes.now = scopes.fresh();
      window.htmx?.process(e.main); window.PFViz?.scan(e.main); window.lucide?.createIcons();
    }
    window.paceforgeArrived?.(how === 'none' || !!e.here);
    if (!live) run(e.main, e.scripts, scopes.now);
    (e.scrolls || []).forEach(function (s) { s[0].scrollTop = s[1]; s[0].scrollLeft = s[2]; });
    var hash = url(target).hash, there = !!left && (!hash || url(target).searchParams.has('app_nav') || how === 'none');
    window.PFPageState?.restore(left || null, there);
    if (!left && !hash) scrollTo({ top: 0, behavior: 'instant' });
    if (live && hash && !there) window.dispatchEvent(new HashChangeEvent('hashchange'));
    // the new page takes the focus (it stayed on the link, now out of the document): a screen reader reads it from its
    // start, the scroll stays where it was put
    try { e.main.focus({ preventScroll: true }); } catch (_) {}
    if (READING.includes(location.pathname)) window.paceforgeRefresh?.loaded();
    document.dispatchEvent(new CustomEvent('pf:tabchange', { detail: { live: live } }));
    ahead();
  }

  // ── what the server answers ──
  function hardNavigation(target, how) {
    clear(); progress(true, target);
    // the server's normal authenticated navigation: nothing kept may survive another account or an expired session
    if (how === 'none' || how === 'replace') location.replace(target); else location.href = target;
  }
  async function ask(target, options, signal) {
    var response = await fetch(target, Object.assign({ credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'text/html' }, signal: signal }, options));
    return { response: response, text: await response.text(), at: Date.now() };
  }
  // a page read: null when a whole document took over, or when a later navigation did
  function check(answer, target, ticket, how) {
    var response = answer.response, to = response.url || target;
    if (response.redirected && canonical(to) !== canonical(target) && !eligible(to) || [401, 403].includes(response.status)) { hardNavigation(to, how); return null; }
    if (!response.ok) throw new Error('navigation-unavailable');
    var doc = new DOMParser().parseFromString(answer.text, 'text/html'), next = doc.getElementById('main-content');
    if (!next || next.dataset.account !== account) { hardNavigation(to, how); return null; }
    // a deployment may change the HTML/JS contract while this document is open
    if (build && next.dataset.build && next.dataset.build !== build) { hardNavigation(to, how); return null; }
    return doc;
  }
  async function get(target, ticket, how) {
    var observed = revision, answer;
    controller = new AbortController(); var active = controller;
    var timeout = setTimeout(function () { active.abort(); }, 20000), began = Date.now();
    try {
      var ready = early && early.key === canonical(target) && early.revision === revision && Date.now() - early.at < 10000 ? early.answer : null;
      early = null;
      answer = (ready && await ready) || await ask(target, null, active.signal);
      // the site between two versions (some 20 s without an answer at each one): the page shown stays, the bar runs
      while ([502, 503, 504].includes(answer.response.status) && Date.now() - began < DEPLOY_MS && ticket === generation) {
        clearTimeout(timeout);
        await new Promise(function (next) { setTimeout(next, 1500); });
        if (ticket === generation) answer = await ask(target, null, active.signal);
      }
      if (ticket !== generation) return null;
      if (observed !== revision) return get(target, ticket, how);
      var doc = check(answer, target, ticket, how);
      return doc && { doc: doc, at: answer.at, url: answer.response.redirected ? answer.response.url : target };
    } finally { clearTimeout(timeout); }
  }
  function entry(doc, readAt) {
    return { main: doc.getElementById('main-content'), scripts: doc.getElementById('page-scripts'), title: doc.title, at: readAt, source: sourceOf(doc), frame: frame(doc), doc: doc };
  }
  // the page shown again is asked once more, quietly; the same answer changes nothing
  async function revalidate(target, ticket) {
    try {
      var got = await get(target, ticket, 'none');
      if (!got || ticket !== generation || canonical(location.href) !== canonical(target)) return;
      if (canonical(got.url) !== canonical(target)) return;
      lastRead = got.at;
      var same = source && !changed && sourceOf(got.doc) === source, observed = revision;
      if (same) return;
      var next = sourceOf(got.doc), valid = function () { return ticket === generation && observed === revision; };
      if (READING.includes(path(target))) {
        await window.paceforgeRefresh?.applyDocument(got.doc, location.href, valid);
        if (!valid()) return;
        source = next; changed = false;
        window.paceforgeRefresh?.loaded();
        document.dispatchEvent(new CustomEvent('pf:tabupdated'));
        return;
      }
      // never under a finger, a field being filled or something open over the page
      await window.paceforgeRefresh?.still();
      if (!valid() || touched || document.querySelector('.pf-sheet-open, .pf-chat-open, .pf-coach-addmenu[open], dialog[open]')) return;
      await files(got.doc);
      if (!valid() || touched) return;
      var e = entry(got.doc, got.at);
      renew(e);
    } catch (_) { /* a failed quiet read keeps the page already shown */ }
  }
  // the same page, drawn again where it was
  function renew(e) {
    var key = canonical(mounted), target = mounted;
    e.state = window.PFPageState?.capture(); e.here = true;
    mount(e, target, 'none');
    var before = kept.get(key);
    if (before && before.main !== e.main) { forget(before); kept.delete(key); }
  }
  // The barrier before leaving, which the installed apps call: what a race's plan has to save goes first
  // (paceforgeBeforeLeave, asked by the app itself); nothing of the other pages waits.
  function beforeLeave() { return Promise.resolve(); }

  async function navigate(href, nonce, push) {
    var how = push === false ? 'none' : push === 'replace' ? 'replace' : 'push';
    if (!eligible(href) || !eligible(mounted)) return false;
    var target = url(href).href, ticket = ++generation;
    controller?.abort();
    if (new Date().toDateString() !== day) { drop(); day = new Date().toDateString(); }
    var current = main();
    if (!current || current.dataset.account !== account) { hardNavigation(target, how); return true; }
    if (window.paceforgeBeforeLeave && closing(mounted)) {
      try { await window.paceforgeBeforeLeave(); }
      catch (_) { if (how === 'none') { var stay = mounted; history.pushState(null, '', stay); } return true; }
      if (ticket !== generation) return true;
    }
    var key = canonical(target), e = kept.get(key), age = e ? Date.now() - e.at : 0;
    if (e && !e.stale && e.main && age < (e.ahead ? AHEAD_MS : SHOWN_MS) && key !== canonical(mounted)) {
      if (e.doc) {
        try { await files(e.doc); } catch (_) {}
        if (ticket !== generation) return true;
        e.doc = null;
      }
      kept.delete(key);
      mount(e, target, how);
      notify(nonce, target, 'ready');
      if (age > QUIET_MS) void revalidate(target, ticket);
      return true;
    }
    progress(true, target);
    try {
      var got = await get(target, ticket, how);
      if (!got) return true;
      if (nonce && canonical(got.url) !== key) { hardNavigation(got.url, how); return true; }
      await files(got.doc);
      await seen();
      if (ticket !== generation) return true;
      var next = entry(got.doc, got.at);
      // read again after a change, on a return: at the place it was left
      if (e && e.state) next.state = e.state;
      if (e) { forget(e); kept.delete(key); }
      var to = canonical(got.url) === key ? target : got.url;
      // the app opens this same page again (Réglages): without the anchor its last form left (« #official-wahoo »), which
      // the app took for another page, its loader over Réglages for ever (25 Dec 2026)
      if (nonce && key === canonical(mounted) && url(mounted).hash !== url(target).hash) history.replaceState(history.state, '', target);
      if (key === canonical(mounted)) renew(next);
      else mount(next, to, how === 'none' && to !== target ? 'replace' : how);
      notify(nonce, target, 'ready');
    } catch (error) {
      if (ticket === generation) hardNavigation(target, how);
    } finally { back = null; }
    return true;
  }
  // « Retour »: the entry of this document that shows that page, else the page itself
  var back = null;
  function travel(href) {
    if (!eligible(href) || !eligible(mounted)) return false;
    var to = canonical(href);
    back = to;
    for (var i = at - 1; i >= 0; i--) if (trail[i] && canonical(trail[i]) === to) { history.go(i - at); return true; }
    void navigate(href);
    return true;
  }
  function go(href) {
    if (!eligible(href) || !eligible(mounted)) { location.href = href; return; }
    void navigate(href);
  }
  // a setting kept behind the page, which shows it already (quick-save.js): the other pages are read again
  function saved() { invalidate(); changed = true; ahead(); }
  function reload() { invalidate(); void navigate(location.href, undefined, false).then(function (here) { if (!here) location.reload(); }); }

  // ── the other tabs, read while nothing else happens ──
  var idle = null;
  function ahead() {
    clearTimeout(idle);
    idle = setTimeout(async function () {
      if (document.hidden || navigator.connection?.saveData) return;
      var tabs = Array.prototype.map.call(document.querySelectorAll('.pf-tabbar a'), function (a) { return a.href; });
      for (var i = 0; i < tabs.length; i++) {
        var key = canonical(tabs[i]), e = kept.get(key), ticket = generation, seen = revision;
        if (!eligible(tabs[i]) || key === canonical(mounted) || (e && !e.stale && Date.now() - e.at < SHOWN_MS && !(e.ahead && Date.now() - e.at > AHEAD_MS))) continue;
        try {
          var answer = await ask(tabs[i]);
          if (ticket !== generation || seen !== revision) return;
          if (!answer.response.ok || answer.response.redirected) continue;
          var doc = new DOMParser().parseFromString(answer.text, 'text/html'), next = doc.getElementById('main-content');
          if (!next || next.dataset.account !== account || next.dataset.build !== build) return;
          var fresh = entry(doc, answer.at); fresh.ahead = true;
          if (e) { fresh.state = e.state; forget(e); }   // left somewhere precise: shown there
          keep(key, fresh);
        } catch (_) { return; }
      }
    }, 1500);
  }
  // a link pressed is asked for before the finger is up
  var press = null;
  document.addEventListener('pointerdown', function (event) {
    clearTimeout(press);
    var a = event.target.closest && event.target.closest('a[href]');
    if (!a || event.button || !followed(a) || canonical(a.href) === canonical(mounted) || window.paceforgeBeforeLeave) return;
    var key = canonical(a.href), e = kept.get(key);
    if (e && !e.stale) return;
    press = setTimeout(function () {
      var answer = ask(a.href).catch(function () { return null; });
      early = { key: key, at: Date.now(), revision: revision, answer: answer };
    }, 50);
  }, { passive: true });
  ['pointercancel', 'scroll'].forEach(function (n) { window.addEventListener(n, function () { clearTimeout(press); }, { passive: true, capture: true }); });

  // ── links and forms ──
  function followed(a) {
    return !a.target && !a.hasAttribute('download') && !a.hasAttribute('hx-get') && !a.hasAttribute('hx-post') && eligible(a.href) && eligible(mounted);
  }
  document.addEventListener('click', function (event) {
    if (event.target.closest('[data-range]')) rememberLocation();
    var a = event.target.closest('a[href]');
    if (!a || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || !followed(a)) return;
    if (canonical(a.href) === canonical(location.href) && (url(a.href).hash || a.getAttribute('href').charAt(0) === '#')) return;
    event.preventDefault();
    if (canonical(a.href) === canonical(location.href)) reload(); else void navigate(a.href);
  });
  async function send(form, submitter) {
    if (form.dataset.pfSending) return;
    form.dataset.pfSending = '1';
    var data = new URLSearchParams(new FormData(form)), ticket = ++generation, shown = mounted;
    if (submitter && submitter.name) data.append(submitter.name, submitter.value);
    controller?.abort(); progress(true);
    // a switch moves under the finger; the page drawn again after it has the last word
    var flip = submitter && submitter.getAttribute('role') === 'switch' ? submitter.getAttribute('aria-checked') : null;
    if (flip) submitter.setAttribute('aria-checked', String(flip !== 'true'));
    try {
      var answer = await ask(form.getAttribute('action') || location.href, { method: 'POST', body: data });
      invalidate();
      if (ticket !== generation) return;
      var response = answer.response, to = response.url;
      if (!response.redirected && response.status >= 500) { progress(false); if (flip) submitter.setAttribute('aria-checked', flip); window.pfToast('Impossible d’enregistrer. Réessaie.'); return; }
      var doc = new DOMParser().parseFromString(answer.text, 'text/html'), next = doc.getElementById('main-content');
      if (!next || next.dataset.account !== account || next.dataset.build !== build || (response.redirected && !eligible(to))) {
        hardNavigation(response.redirected ? to : shown, 'push'); return;
      }
      await files(doc);
      if (ticket !== generation) return;
      var e = entry(doc, answer.at);
      // refused, or a setting saved: the same page, where it was. Else the page after the form takes its place
      if (!response.redirected || screen(to) === screen(shown)) {
        if (response.redirected && canonical(to) !== canonical(shown)) history.replaceState(history.state, '', to);
        renew(e);
      } else {
        mount(e, to, 'replace');
        var sent = kept.get(canonical(shown));   // the form just sent is not a page to find again, filled
        if (sent) { forget(sent); kept.delete(canonical(shown)); }
      }
    } catch (_) {
      // sent or not, nobody knows: never sent twice; the page is read again
      invalidate();
      if (flip) submitter.setAttribute('aria-checked', flip);
      if (ticket === generation) { progress(false); window.pfToast('Connexion interrompue. Vérifie, puis réessaie.'); }
    } finally { delete form.dataset.pfSending; }
  }
  function sendable(form) {
    if ((form.getAttribute('method') || '').toLowerCase() !== 'post' || form.target || form.hasAttribute('hx-post') || form.querySelector('input[type=file]')) return false;
    var to = url(form.getAttribute('action') || location.href);
    return everywhere() && to.origin === location.origin && POST.test(to.pathname) && eligible(mounted);
  }
  document.addEventListener('submit', function (event) {
    if (event.defaultPrevented || !event.target.matches('form') || !sendable(event.target)) return;
    event.preventDefault();
    void send(event.target, event.submitter);
  });
  // a form sent by a script once its question is answered (form.submit() says nothing to the page)
  window.pfSend = function (form) { if (sendable(form)) void send(form); else form.submit(); };

  // ── a change makes what is kept out of date ──
  document.addEventListener('htmx:afterRequest', function (event) {
    var asked = event.detail.requestConfig;
    changed = true;
    if (asked && String(asked.verb).toLowerCase() !== 'get' && event.detail.successful) { invalidate(); ahead(); }
  });
  var fetched = window.fetch;
  window.fetch = function (input, options) {
    var answer = fetched.apply(this, arguments), method = (options && options.method || 'GET').toUpperCase();
    var to = typeof input === 'string' ? path(input) : '';
    if (method !== 'GET' && !/^\/(coaching\/push|sante\/sync|api\/sync|api\/simulator\/weather)$/.test(to)) {
      answer.then(function (r) { if (r.ok) { invalidate(); } }, function () {});
    }
    return answer;
  };
  // the server sends the page elsewhere (a GPX imported, a plan reset)
  document.addEventListener('htmx:beforeOnLoad', function (event) {
    var xhr = event.detail.xhr, to = xhr && xhr.getResponseHeader('HX-Redirect');
    if (!to || !eligible(to) || !eligible(mounted)) return;
    event.preventDefault(); invalidate();
    if (canonical(to) === canonical(mounted)) reload(); else void navigate(to);
  });
  ['input', 'change'].forEach(function (n) { document.addEventListener(n, function (event) { if (event.isTrusted) touched = true; }, true); });

  window.paceforgeTabs = { navigate: navigate, clear: clear, cancel: cancel, beforeLeave: beforeLeave, invalidate: invalidate, rememberLocation: rememberLocation,
    travel: travel, go: go, reload: reload, saved: saved, eligible: eligible, epoch: function () { return generation; } };
  window.addEventListener('hashchange', rememberLocation);
  // before the page's own listeners: a page left must not write its address over the one gone to
  window.addEventListener('popstate', function (event) {
    var was = mounted;
    at = (event.state && event.state.pfAt) || 0; trail[at] = location.href;
    if (canonical(was) === canonical(location.href)) { mounted = location.href; rememberLocation(); return; }
    event.stopImmediatePropagation();
    if (eligible(location.href) && eligible(was)) void navigate(location.href, undefined, false);
    else { clear(); location.reload(); }
  }, true);
  window.addEventListener('pagehide', clear);
  if (document.readyState === 'complete') ahead(); else window.addEventListener('load', ahead);
})();
