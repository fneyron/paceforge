/* « ‹ Retour », the same everywhere (owner, 23 Dec 2026: Coaching › « Événement » › back landed on the events' list,
   never opened; docs/navigation.md).
   - A page's back link leads to the page it was opened FROM, named by it, at the day, the scroll and the folds it was
     left with; the link's own href (the page above, in the site's order) serves a page reached from nowhere: a
     notification, a shared address, no script.
   - A form just sent is never a place to go back to: the page after it takes over the form's own way back.
   - Kept for this tab only (sessionStorage), per account: for each page, the one it came from.
   - Inside the iPhone app, a slide from the left edge is the back link; the app's own buttons use paceforgeBack
     (Android's back key) and paceforgeTabAgain (the active tab touched again). */
(function () {
  'use strict';
  if (window.paceforgeBack) return;
  var KEY = 'pf-nav', MAX = 60, LEAVE_MS = 60000;
  var TABS = { '/sante': 'Santé', '/coaching': 'Coaching', '/simulator': 'Mes courses', '/activities': 'Activités' };
  var root = document.documentElement, moved = false, leaving = false;

  // ── addresses ──
  function clean(href) {  // without the app's own marker nor the anchor: the scroll is restored by page-state.js
    var u = new URL(href, location.href);
    u.searchParams.delete('app_nav');
    return u.pathname + u.search;
  }
  function redo(u) { return u.searchParams.get('refaire') === '1'; }
  function screen(href) {  // which page it is, whatever its day, its filter
    var u = new URL(href, location.href);
    // « Modifier mon plan », then « Objectif et volume » opened from it
    return u.pathname + (redo(u) ? '?refaire=1' + (u.searchParams.has('objectif') || u.searchParams.has('course') ? '&objectif=1' : '') : '');
  }
  function isTab(key) { return Object.prototype.hasOwnProperty.call(TABS, key); }

  // ── what is kept ──
  function read() {
    try { var s = JSON.parse(sessionStorage.getItem(KEY)); if (s && s.from) return s; } catch (_) { /* private mode */ }
    return { account: null, from: {}, leave: null };
  }
  function write(s) {
    var keys = Object.keys(s.from);
    keys.slice(0, Math.max(0, keys.length - MAX)).forEach(function (k) { delete s.from[k]; });
    try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch (_) { /* private mode: the links' own href */ }
  }
  function before(s, key, wanted) {  // `wanted` is on the way back from `key`
    for (var i = 0; s.from[key] && i < MAX; i++) {
      key = screen(s.from[key].url);
      if (key === wanted) return true;
    }
    return false;
  }
  function label() {
    var key = screen(location.href), named = document.querySelector('[data-screen-label]');
    if (named) return named.getAttribute('data-screen-label');
    if (isTab(key)) return TABS[key];
    var h1 = document.querySelector('#main-content h1, main h1');
    return (h1 ? h1.textContent : '').replace(/\s+/g, ' ').trim().slice(0, 60) || 'Retour';
  }
  function leave(submit) {
    var s = read();
    s.leave = { url: clean(location.href), label: label(), at: Date.now(),
      submit: !!submit || !!document.querySelector('.pf-errpage') };   // an error page is no place to go back to either
    write(s);
  }

  // ── arriving ── (`again`: back on a page of this document, or the same one drawn again: no link followed)
  var here;
  function arrive(again) {
    var store = read(), main = document.getElementById('main-content');
    here = screen(location.href);
    var account = main && main.dataset.account;
    if (account && store.account !== account) store = { account: account, from: {}, leave: store.account ? null : store.leave };
    var last = store.leave;
    store.leave = null;
    // the app opening a tab where it was left (app_nav) is no link followed; Réglages is, though the app opens it
    var opened = !new URL(location.href).searchParams.has('app_nav') || (last && last.app && here === '/settings');
    if (last && opened && Date.now() - last.at < LEAVE_MS && !again && !isTab(here)) {
      var left = screen(last.url), origin = last.submit ? store.from[left] : { url: last.url, label: last.label };
      if (origin && left !== here && screen(origin.url) !== here && !before(store, left, here)) {
        delete store.from[here];   // the latest last: the oldest are dropped first
        store.from[here] = origin;
      }
    }
    // a tab reached by a link keeps no way back of its own; what that link opened over it does (Coaching: the session
    // of « Séance du jour », coaching-calendar.js), and goes back there
    window.paceforgeCameFrom = last && opened && !again && !last.submit && Date.now() - last.at < LEAVE_MS && screen(last.url) !== here
      ? { url: last.url, label: last.label } : null;
    write(store);
  }
  var nav = performance.getEntriesByType && performance.getEntriesByType('navigation')[0];
  arrive(!!nav && nav.type !== 'navigate');
  try {
    window.paceforgeReturning = sessionStorage.getItem(KEY + '-to') === clean(location.href);
    sessionStorage.removeItem(KEY + '-to');
  } catch (_) { /* private mode */ }

  function paint() {
    var origin = read().from[here];
    if (!origin) return;
    document.querySelectorAll('a.pf-back, a[data-back]').forEach(function (a) {
      if (a.matches('[data-sclose], [data-back-fixed], .pf-old-shell-only')) return;
      a.hidden = false;
      var same = screen(a.href) === screen(origin.url);
      a.setAttribute('href', origin.url);
      if (same || !a.classList.contains('pf-back')) return;   // the page above, already named; « Annuler » keeps its word
      Array.prototype.slice.call(a.childNodes).forEach(function (n) { if (n.nodeName.toLowerCase() !== 'svg') n.remove(); });
      var text = document.createElement('span');
      text.className = 'pf-back-to'; text.textContent = origin.label;
      a.appendChild(text);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', paint, { once: true }); else paint();
  document.addEventListener('pf:refreshed', paint);

  // another page took this one's place in the same document (tab-navigation.js)
  window.paceforgeArrived = function (again) { leaving = false; arrive(again); paint(); tell(); };
  function show(href) { if (window.paceforgeTabs) window.paceforgeTabs.go(href); else location.href = href; }

  // ── going back ──
  function travel(href) {
    if (window.paceforgeTabs && window.paceforgeTabs.travel(href)) return;
    var to = clean(href), left = false;
    function plain() { if (!left) location.href = to; }
    window.addEventListener('pagehide', function () { left = true; }, { once: true });
    try { sessionStorage.setItem(KEY + '-to', to); } catch (_) { /* private mode */ }
    // from Réglages the app must see a real navigation: it leaves its own Réglages screen on it
    if (window.ReactNativeWebView && here === '/settings') { plain(); return; }
    // the page itself, further back in this tab's history: it comes back as it was, and the form in between is gone
    var past = window.navigation && navigation.entries && navigation.currentEntry ? navigation.entries() : [];
    for (var i = past.length ? navigation.currentEntry.index - 1 : -1; i >= 0; i--) {
      if (past[i].url && clean(past[i].url) === to) {
        navigation.traverseTo(past[i].key).committed.catch(plain);
        return;
      }
    }
    var ref = null;
    try { ref = document.referrer && new URL(document.referrer); } catch (_) { /* none */ }
    if (!past.length && !moved && ref && ref.origin === location.origin && clean(ref.href) === to && history.length > 1) {
      history.back();
      setTimeout(plain, 2500);
      return;
    }
    plain();
  }
  // the way back of what a page shows over itself, opened from another page: as its own back link would
  window.paceforgeBackTo = function (href) { go(function () { travel(href); }); };
  window.addEventListener('hashchange', function () { moved = true; });
  // what a page still has to save goes first (a race plan); a save that failed says so there, and the page stays
  function go(act) {
    if (leaving) return;
    leaving = true;
    Promise.resolve(window.paceforgeBeforeLeave && window.paceforgeBeforeLeave()).then(function () {
      if (window.paceforgeRememberPage) window.paceforgeRememberPage();
      act();
    }).catch(function () { rest(); }).finally(function () { setTimeout(function () { leaving = false; }, 600); });
  }

  function plainClick(event) { return !(event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey); }
  // the page left by a link: said before anything can cancel the click (one that stays is overwritten by the next)
  window.addEventListener('click', function (event) {
    var a = event.target.closest && event.target.closest('a[href]');
    if (!a || !plainClick(event) || a.target || a.hasAttribute('download') || a.matches('.pf-back, [data-back]')) return;
    var u = new URL(a.href, location.href);
    if (u.protocol === 'paceforge:') {
      leave(false);
      var s = read(); if (s.leave) { s.leave.app = true; write(s); }
    } else if (u.origin === location.origin && screen(u.href) !== screen(location.href)) leave(false);
  }, true);
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (/\/auth\/logout$/.test(form.action || '')) { try { sessionStorage.removeItem(KEY); } catch (_) {} return; }
    if (!event.defaultPrevented) leave(true);
  });
  document.addEventListener('click', function (event) {
    if (event.defaultPrevented || !plainClick(event) || !event.target.closest) return;
    var back = event.target.closest('a.pf-back, a[data-back]');
    if (back) {
      if (back.matches('[data-sclose], [data-back-fixed]')) return;
      event.preventDefault();
      go(function () { travel(back.href); });
      return;
    }
    // the site's own bars: the tab already open goes back to the top first
    var tab = event.target.closest('.pf-tabbar a, .pf-nav a');
    if (tab && screen(tab.href) === screen(location.href) && scrollY > 8) { event.preventDefault(); top(); }
  });

  function top() { scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' }); }
  function chat() { return document.querySelector('.pf-chat-over .pf-chat-close'); }   // the chat over the page (chat-button.js)
  function shown() {  // the way back on screen: the chat's cross, then an open session's « Retour », then the page's
    if (chat()) return chat();
    var all = Array.prototype.slice.call(document.querySelectorAll('.pf-cal-session.is-open [data-sclose], a.pf-back:not([data-sclose])'));
    return all.filter(function (a) { return !a.matches('.pf-old-shell-only') && a.getClientRects().length; })[0] || null;
  }
  window.paceforgeBack = function () {
    var a = chat() || document.querySelector('.pf-coach-addmenu[open] [data-pclose]') || shown();   // the day's panel first
    if (a) a.click();
    return !!a;
  };
  // the active tab touched again: its page from the top, then its first state (Coaching: today); a page opened from
  // it: back to the tab
  window.paceforgeTabAgain = function (path) {
    var open = chat() || document.querySelector('.pf-coach-addmenu[open] [data-pclose], .pf-cal-session.is-open [data-sclose]');
    if (open) { open.click(); return true; }
    if (screen(location.href) === path) {
      if (scrollY > 8) top();
      else if (clean(location.href) !== path) show(path);
      return true;
    }
    go(function () { show(path); });
    return true;
  };

  // ── the slide from the left edge, in the iPhone app (Android and the browsers have their own) ──
  var EDGE = 24, slide = null, still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  function rest() {
    if (!slide || !slide.el) { slide = null; return; }
    var el = slide.el; slide = null;
    el.style.transition = still ? '' : 'transform .2s ease-out';
    el.style.transform = '';
    setTimeout(function () { el.style.transition = el.style.boxShadow = ''; root.classList.remove('pf-sliding'); }, 220);
  }
  var ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  if (window.ReactNativeWebView && ios) {
    document.addEventListener('touchstart', function (event) {
      var t = event.touches[0];
      if (slide || leaving || event.touches.length !== 1 || t.clientX > EDGE) return;
      if (event.target.closest && event.target.closest('input, select, textarea, [contenteditable]')) return;
      var link = shown();
      if (link) slide = { link: link, x: t.clientX, y: t.clientY, at: Date.now(), dx: 0, el: null };
    }, { passive: true });
    document.addEventListener('touchmove', function (event) {
      if (!slide || slide.done) return;
      var t = event.touches[0], dx = t.clientX - slide.x, dy = t.clientY - slide.y;
      if (!slide.el) {
        if (Math.abs(dy) > 10 && Math.abs(dy) > dx) { slide = null; return; }   // a scroll
        if (dx < 8) return;
        slide.el = slide.link.closest('.pf-cal-sbody, .pf-chat-over > .pf-chat-page') || document.getElementById('main-content') || document.body;
        root.classList.add('pf-sliding');
        slide.el.style.boxShadow = '-8px 0 24px rgb(0 0 0 / .12)';
      }
      if (event.cancelable) event.preventDefault();
      slide.dx = Math.max(0, dx);
      slide.el.style.transform = 'translateX(' + slide.dx + 'px)';
    }, { passive: false });
    var end = function (event) {
      if (!slide || slide.done) return;
      if (!slide.el) { slide = null; return; }
      var fast = slide.dx > 50 && slide.dx / (Date.now() - slide.at) > .4;
      if (event.type === 'touchcancel' || !(fast || slide.dx > innerWidth * .35)) { rest(); return; }
      var s = slide; s.done = true;
      s.el.style.transition = still ? '' : 'transform .16s ease-out';
      s.el.style.transform = 'translateX(100%)';
      setTimeout(function () {
        s.link.click();
        // a session closed in place: its panel is ready to open again; a page that stayed (a save failed) comes back
        setTimeout(function () { if (slide === s) rest(); }, s.link.matches('[data-sclose], .pf-chat-over *') ? 60 : 4000);
      }, still ? 0 : 150);
    };
    document.addEventListener('touchend', end, { passive: true });
    document.addEventListener('touchcancel', end, { passive: true });
    window.addEventListener('pageshow', function (event) { if (event.persisted) rest(); });
  }

  // the app learns that this page knows its way back (its « Retour aux réglages » button then steps aside)
  function tell() {
    if (window.ReactNativeWebView) window.ReactNativeWebView.postMessage(JSON.stringify({ type: 'page-back', page_url: location.href, link: !!shown() }));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', tell, { once: true }); else tell();
})();
