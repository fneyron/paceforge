/* The chat's floating button (base.html; owner, 24 Dec 2026: « l'icone pour discuter devrait être flottant et dispo
   parrtout », then « sur le plan le coaching ou les courses non ? »), at the same place on every page of the two.
   - It must cover nothing one is reading: aside while the page, or a session opened full screen, goes down; back at the
     first move up, and at the end.
   - The chat opens OVER the page, which stays loaded under it (owner, 25 Dec 2026: « Quand je réduis le chat ça
     recharge la page coaching […] ce n'est pas fluide »): closing it shows the page as it was, at once. A new tab, a
     missing script or a refused answer: the chat's own page, as before. A proposal applied redraws the calendar
     underneath, while the chat is still open.
   - In Coaching it opens the chat on the session on screen: the one opened on a phone, the one beside the calendar on a
     computer when its day is not today (today's is what the chat proposes by itself). */
(function () {
  'use strict';
  var button = document.getElementById('chat-button');
  if (!button) return;
  var last = new WeakMap(), STEP = 6, plain = button.getAttribute('href');
  document.addEventListener('scroll', function (event) {
    var page = event.target === document, box = page ? document.scrollingElement : event.target;
    if (!box || (!page && !(box.matches && box.matches('.pf-cal-session.is-open > .pf-cal-sbody')))) return;
    var top = Math.max(0, box.scrollTop), before = last.get(box) || 0;
    var end = top + box.clientHeight >= box.scrollHeight - 4;
    if (end || top < 8) button.classList.remove('is-aside');
    else if (Math.abs(top - before) < STEP) return;
    else button.classList.toggle('is-aside', top > before);
    last.set(box, top);
  }, { capture: true, passive: true });

  function session() {
    var open = document.querySelector('.pf-cal-session.is-open[data-sid^="s"]');
    if (open || !matchMedia('(min-width: 900px)').matches) return open;
    var day = document.querySelector('.pf-cal-day.is-selected');
    return day && !day.classList.contains('is-today') ? document.querySelector('.pf-cal-page .pf-cal-session[data-sid^="s"]') : null;
  }
  // read when it is about to be used: the calendar is swapped in place after every action
  function aim() {
    if (!document.querySelector('.pf-cal-page')) return;
    var art = session();
    button.setAttribute('href', art ? '/coaching/discussion?seance=' + art.dataset.sid.slice(1) : plain);
  }
  ['pointerdown', 'focus', 'click'].forEach(function (name) { button.addEventListener(name, aim, true); });
  // another page in place of this one (tab-navigation.js shows or hides the button, and gives it that page's address)
  document.addEventListener('pf:leave', function () { if (over) { pushed = false; close(); } });
  document.addEventListener('pf:tabchange', function () {
    plain = button.getAttribute('href');
    button.classList.remove('is-aside');
  });
  // a session opened or closed: the button is there, whatever the page behind it did
  document.addEventListener('click', function (event) {
    if (event.target.closest && event.target.closest('[data-sopen], [data-sclose], .pf-cal-day')) button.classList.remove('is-aside');
  });

  // ── the chat over the page ──
  var root = document.documentElement, over = null, page = null, ends = null, pushed = false;
  var PHONE = matchMedia('(max-width: 899px)'), still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  function start() {
    if (ends) ends.abort();
    ends = new AbortController();
    page.removeAttribute('data-screen-label');   // (back.js names the page under it)
    var cross = page.querySelector('.pf-chat-close');
    cross.addEventListener('click', function (event) { event.preventDefault(); close(); });
    if (window.htmx) window.htmx.process(page);
    window.pfPlanChat(page, ends.signal);
  }
  // what the server answered, in the window already open
  function fill(html) {
    var next = new DOMParser().parseFromString(html, 'text/html').querySelector('.pf-chat-page');
    if (!next) return false;
    page.className = next.className;
    page.replaceChildren.apply(page, Array.prototype.slice.call(next.childNodes));
    start();
    return true;
  }
  function ask(url, options, failed) {
    var mine = page;
    fetch(url, Object.assign({ credentials: 'same-origin', headers: { Accept: 'text/html' } }, options)).then(function (r) {
      return r.ok ? r.text() : '';
    }).then(function (html) { if (page === mine && !fill(html)) failed(); }, function () { if (page === mine) failed(); });
  }
  function open(url) {
    over = document.createElement('div');
    over.className = 'pf-chat-over';
    over.setAttribute('role', 'dialog');
    over.setAttribute('aria-label', 'Discuter de mon plan');
    over.innerHTML = '<div class="pf-chat-page is-on is-opening"><div class="pf-chat-head"><h1 class="pf-h1 pf-h1-sub">Discuter de mon plan</h1>' +
      '<a class="pf-back pf-chat-close" href="/coaching" aria-label="Fermer la discussion"><svg class="w-5 h-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></a></div>' +
      '<div class="pf-chat" role="status"><span class="sr-only">La discussion s’ouvre…</span><i class="pf-chat-dots" aria-hidden="true"><b></b><b></b><b></b></i></div></div>';
    page = over.firstChild;
    document.body.appendChild(over);
    root.classList.add('pf-chat-open');
    var main = document.getElementById('main-content');
    if (PHONE.matches) {
      over.setAttribute('aria-modal', 'true');
      if (main) main.inert = true;
      // the browser's own back closes it; the app has its gesture and Android's key (back.js)
      if (!window.ReactNativeWebView) { history.pushState(Object.assign({}, history.state, { pfChat: 1 }), '', location.href); pushed = true; }
    }
    start();
    page.querySelector('.pf-chat-close').focus({ preventScroll: true });
    ask(url, {}, function () { location.href = url; });
  }
  function close() {
    if (!over) return;
    var gone = over, sheet = page, slid = !!sheet.style.transform;   // (already slid away by the finger)
    ends.abort();
    over = page = null;
    root.classList.remove('pf-chat-open');
    var main = document.getElementById('main-content');
    if (main) main.inert = false;
    if (pushed) { pushed = false; history.back(); }
    if (slid || still || !PHONE.matches) gone.remove();
    else {
      sheet.style.transition = 'transform .2s ease-in';
      sheet.style.transform = 'translateY(100%)';
      setTimeout(function () { gone.remove(); }, 210);
    }
    button.classList.remove('is-aside');
    button.focus({ preventScroll: true });
  }
  window.addEventListener('popstate', function () {
    if (over && pushed && !(history.state && history.state.pfChat)) { pushed = false; close(); }
  });
  button.addEventListener('click', function (event) {
    if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (!window.pfPlanChat || !window.htmx || !window.AbortController || !Element.prototype.replaceChildren) return;
    event.preventDefault();
    if (!over) open(button.href);
  });
  // « Activer », « Effacer », « Désactiver »: their answer in the window too (the messages are htmx's)
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!over || !over.contains(form) || event.defaultPrevented || form.hasAttribute('hx-post')) return;
    event.preventDefault();
    var data = new URLSearchParams(new FormData(form));
    if (event.submitter && event.submitter.name) data.set(event.submitter.name, event.submitter.value);
    ask(form.action, { method: 'POST', body: data }, function () { window.pfToast('Impossible d’enregistrer. Réessaie.'); });
  }, true);
  // « Voir dans mon plan »: the calendar is right there
  document.addEventListener('click', function (event) {
    var link = event.target.closest && event.target.closest('.pf-chat-over .pf-chat-done a'), plan = document.querySelector('#coach-main');
    if (!link || !plan || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    var to = new URL(link.href);
    close();
    window.htmx.ajax('GET', to.pathname + to.search, { source: plan, target: '#coach-main', select: '#coach-main', swap: 'outerHTML' }).then(function () {
      var day = to.hash && document.getElementById(to.hash.slice(1));
      if (day) day.scrollIntoView({ block: 'nearest', behavior: still ? 'instant' : 'smooth' });
    });
  }, true);
  // a proposal applied: the calendar under the chat is drawn again now, not when the chat is closed
  document.addEventListener('htmx:afterRequest', function (event) {
    var asked = event.detail.requestConfig, plan = document.querySelector('#coach-main');
    if (!over || !plan || !event.detail.successful || !/\/appliquer$/.test((asked && asked.path) || '')) return;
    window.htmx.ajax('GET', plan.getAttribute('data-at') || location.pathname + location.search, { source: plan, target: '#coach-main', select: '#coach-main', swap: 'outerHTML' });
  });
})();
