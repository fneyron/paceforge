/* Coaching › the calendar (partials/coaching_main.html; docs/coaching.md › « Les écrans »).
   - « Semaine | Mois »: the choice is remembered on this device (localStorage, read before the page is drawn by
     coaching.html; without it the month on a wide screen, the week on a phone) and applied at once —
     both views are in the page. The links are the addresses without JavaScript.
   - The keyboard in the grid: one day in the tab order; the arrow keys move between the days (a row is a week in
     the month), Home / End go to the first and last day, Enter opens the day (the days are links).
   - A tap on a phone opens what it touches (owner, 23 Dec 2026: « C'est quoi le mieux en ux ? »): in the week, a
     session opens over the page, an event its page; a date, an empty day, any day of the month (its cells are too
     small to aim at a session) opens the day's panel, from the bottom: its sessions, then « Une séance », « Un
     événement », « Je suis indisponible » (partials/coaching_day_menu.html, the same block as « + »);
     « Retour » or the phone's back closes it; it stays open through the swaps of its own actions; a notification's
     « C'était comment ? » (#ressenti) opens the session to rate. A session done with a run has no such detail: its
     card and its block in the calendar open the run's page (owner, 23 Dec 2026).
   - By hand: a session is held (a finger HOLD ms, a mouse MOUSE px) and dropped on another day — the move
     « Déplacer » posts, to the same address. The days that take it and those that would put two hard days side by
     side are the server's (data-to, data-warn, coaching_view.drops). A run outside the plan dropped on a session of
     its week: that session goes to the run's day (« C’est ma séance de … »).
   - A horizontal swipe on the week is ‹ or ›.
   Bound once on the page's container: htmx replaces the swapped part after every action. */
(function () {
  'use strict';
  var root = document.querySelector('.pf-coach');
  if (!root || root.dataset.calendar) return;
  root.dataset.calendar = '1';
  var KEY = 'pf-coach-vue-3', HOLD = 250, SLOP = 8, MOUSE = 5, SWIPE = 56;

  // ── « Semaine | Mois » ──
  function page() { return document.querySelector('.pf-cal-page'); }
  function shown() {
    var p = page();
    if (!p) return null;
    var month = p.querySelector('.pf-cal-month-view');
    return month && getComputedStyle(month).display !== 'none' ? 'mois' : 'semaine';
  }
  function mark() {
    var now = shown(), p = page();
    if (!p) return;
    p.querySelectorAll('[data-vue-link]').forEach(function (a) {
      if (a.dataset.vueLink === now) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    });
  }
  document.addEventListener('click', function (event) {
    var link = event.target.closest && event.target.closest('[data-vue-link]');
    if (!link || event.metaKey || event.ctrlKey) return;
    event.preventDefault();
    var vue = link.dataset.vueLink, p = page();
    try { localStorage.setItem(KEY, vue); } catch (_) { /* private mode: the choice holds for this page */ }
    document.documentElement.setAttribute('data-coach-vue', vue);
    if (p) p.removeAttribute('data-vue');
    mark();
    var cell = p && p.querySelector('[data-view="' + vue + '"] .pf-cal-day.is-selected');
    link.focus();
    if (cell && history.replaceState) history.replaceState(null, '', location.pathname + '?jour=' + cell.dataset.day);
  });

  // ── the keyboard in the grid ──
  function daysOf(grid) { return Array.prototype.slice.call(grid.querySelectorAll('a.pf-cal-day')); }
  document.addEventListener('keydown', function (event) {
    var day = event.target.closest && event.target.closest('a.pf-cal-day');
    if (!day) return;
    var grid = day.closest('[data-grid]');
    if (!grid) return;
    var days = daysOf(grid), i = days.indexOf(day), month = grid.classList.contains('pf-cal-month');
    var step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: month ? -7 : -1, ArrowDown: month ? 7 : 1 }[event.key];
    var to = null;
    if (step) to = days[Math.max(0, Math.min(days.length - 1, i + step))];
    else if (event.key === 'Home') to = days[0];
    else if (event.key === 'End') to = days[days.length - 1];
    else if (event.key === ' ') { event.preventDefault(); day.click(); return; }
    if (!to) return;
    event.preventDefault();
    days.forEach(function (d) { d.setAttribute('tabindex', d === to ? '0' : '-1'); });
    to.focus();
  });

  // ── after a swap: the view's switch, the move's instruction, the day's detail on a phone ──
  var opened = false, wanted = null;
  // the session touched in the calendar (owner, 21 Dec 2026: « Et quand on clique sur une séance dans le
  // calendrier ?! »): on a phone its detail opens over the page; the date, an empty day or a day of the month opens
  // the day's panel
  function touched(target, cell) {
    if (cell.closest('.pf-cal-month') || target.closest('.pf-cal-date')) return null;
    var all = cell.querySelectorAll('[data-open], [data-event]');
    return target.closest('[data-open], [data-event]') || (all.length === 1 ? all[0] : null);
  }
  document.addEventListener('click', function (event) {
    var cell = event.target.closest && event.target.closest('a.pf-cal-day');
    if (!cell) return;
    var item = touched(event.target, cell);
    wanted = item ? item.dataset.open : null;
  }, true);
  document.addEventListener('htmx:beforeRequest', function (event) {
    opened = !!(event.target.closest && event.target.closest('a.pf-cal-day')) && event.detail.requestConfig.verb === 'get';   // not a session dropped there
    if (!opened) wanted = null;
    // another week or month asked: said at once, before the answer (owner, 22 Dec 2026: « un temps fou à charger »):
    // its bar taken, the calendar of before pale until the new one replaces it
    var go = event.target.closest && event.target.closest('.pf-cal-bar, .pf-cal-bar-top a[hx-get], .pf-cal-weeklink');
    var p = go && page();
    if (!p) return;
    if (go.classList.contains('pf-cal-bar')) {
      p.querySelectorAll('.pf-cal-bar.is-selected').forEach(function (bar) { bar.classList.remove('is-selected'); });
      go.classList.add('is-selected');
    }
    p.classList.add('is-loading');
  });
  // no answer (the network, an error): the calendar shown stays, no longer pale
  ['htmx:responseError', 'htmx:sendError', 'htmx:timeout'].forEach(function (name) {
    document.addEventListener(name, function () { var p = page(); if (p) p.classList.remove('is-loading'); });
  });
  // ── a session on a phone: the short card opens its whole detail over the page ──
  var PHONE = matchMedia('(max-width: 899px)'), sheet = null;
  function articleOf(id) { return id && document.querySelector('.pf-cal-session[data-sid="' + id + '"]'); }
  function show(art, push) {
    if (!art) return;
    var open = document.querySelector('.pf-cal-session.is-open');
    if (open && open !== art) open.classList.remove('is-open');
    art.classList.add('is-open');
    var opener = art.querySelector('[data-sopen]');
    if (opener) opener.setAttribute('aria-expanded', 'true');
    document.documentElement.classList.add('pf-sheet-open');
    sheet = art.dataset.sid;
    if (push && history.pushState) history.pushState({ pfSheet: sheet }, '', location.href);
  }
  function openSession(art) {
    show(art, true);
    var back = art.querySelector('[data-sclose]');
    if (back) back.focus({ preventScroll: true });
    art.querySelector('.pf-cal-sbody').scrollTop = 0;
  }
  function hide() {
    var art = articleOf(sheet);
    sheet = null;
    document.documentElement.classList.remove('pf-sheet-open');
    if (!art) return;
    art.classList.remove('is-open');
    var opener = art.querySelector('[data-sopen]');
    if (opener) { opener.setAttribute('aria-expanded', 'false'); opener.focus({ preventScroll: true }); }
  }
  document.addEventListener('click', function (event) {
    var opener = event.target.closest && event.target.closest('[data-sopen]');
    if (opener) {
      openSession(opener.closest('.pf-cal-session'));
      return;
    }
    var close = event.target.closest && event.target.closest('[data-sclose]');
    if (!close) return;
    event.preventDefault();
    if (history.state && history.state.pfSheet) history.back(); else hide();
  });
  window.addEventListener('popstate', function () { if (sheet && !(history.state && history.state.pfSheet)) hide(); address(); });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && sheet) { if (history.state && history.state.pfSheet) history.back(); else hide(); }
  });
  (PHONE.addEventListener ? PHONE.addEventListener.bind(PHONE, 'change') : PHONE.addListener.bind(PHONE))(function () {
    if (!PHONE.matches && sheet) hide();
  });
  // ── the day's panel: « + »'s menu, opened on the day tapped ──
  var menu = document.getElementById('coach-addmenu'), sheetOf = menu && menu.querySelector('.pf-coach-menu'), watcher = null;
  function dayPanel() {
    if (!menu) return;
    menu.classList.add('is-day');
    menu.open = true;
    sheetOf.focus({ preventScroll: true });
  }
  function closeMenu() {
    if (!menu.open) return;
    var day = menu.classList.contains('is-day') && page().querySelector('[data-view="' + shown() + '"] .pf-cal-day.is-selected');
    menu.open = false;
    (day || menu.querySelector('summary')).focus({ preventScroll: true });
  }
  if (menu) {
    menu.addEventListener('toggle', function () {
      if (watcher) { watcher.destroy(); watcher = null; }
      if (!menu.open) { menu.classList.remove('is-day'); return; }
      var modal = PHONE.matches;
      ['role', 'aria-modal', 'aria-labelledby'].forEach(function (name, i) {
        if (modal) sheetOf.setAttribute(name, ['dialog', 'true', 'coach-menu-title'][i]); else sheetOf.removeAttribute(name);
      });
      // Android's back key closes it, where the browser can tell (the iPhone app: paceforgeBack, back.js)
      if (modal && window.CloseWatcher) { watcher = new CloseWatcher(); watcher.onclose = closeMenu; }
    });
    document.addEventListener('click', function (event) {
      var one = event.target.closest && event.target.closest('[data-psession]');
      if (one) {   // one panel at a time: the day's leaves before the session's comes
        menu.open = false;
        openSession(articleOf(one.dataset.psession));
      } else if (menu.open && (event.target === menu || !menu.contains(event.target) || event.target.closest('[data-pclose]'))) {
        closeMenu();
      }
    });
    document.addEventListener('keydown', function (event) {
      if (!menu.open) return;
      if (event.key === 'Escape') { event.preventDefault(); closeMenu(); return; }
      if (event.key !== 'Tab' || !PHONE.matches) return;
      var all = Array.prototype.filter.call(sheetOf.querySelectorAll('a[href], button'), function (el) { return el.getClientRects().length; });
      var last = all[all.length - 1], from = document.activeElement;
      if (event.shiftKey ? from === all[0] || from === sheetOf : from === last) { event.preventDefault(); (event.shiftKey ? last : all[0]).focus(); }
    });
    // a slide down closes it (the finger starts anywhere on it, its list at the top)
    var y0 = null, dy = 0;
    sheetOf.addEventListener('touchstart', function (event) { y0 = PHONE.matches && sheetOf.scrollTop <= 0 ? event.touches[0].clientY : null; dy = 0; }, { passive: true });
    sheetOf.addEventListener('touchmove', function (event) {
      if (y0 === null) return;
      dy = Math.max(0, event.touches[0].clientY - y0);
      if (dy > 6 && event.cancelable) event.preventDefault();
      sheetOf.style.transform = dy > 6 ? 'translateY(' + dy + 'px)' : '';
    }, { passive: false });
    ['touchend', 'touchcancel'].forEach(function (name) {
      sheetOf.addEventListener(name, function (event) {
        sheetOf.style.transform = '';
        if (y0 !== null && dy > 70 && event.type === 'touchend') closeMenu();
        y0 = null;
      });
    });
    menu.addEventListener('htmx:beforeRequest', closeMenu);
  }
  // a run's page opened by the script: a real link followed, so that its « Retour » knows where it comes from (back.js)
  function goTo(href) {
    var a = document.createElement('a');
    a.href = href; a.hidden = true;
    document.body.appendChild(a); a.click(); a.remove();
  }
  // « Séance du jour » tapped (#seance-du-jour; owner, 25 Dec 2026): the day's one session opens; a day that holds several (a run
  // and « Renforcement ») opens its panel, where each is one tap away. A wide screen shows them beside the calendar.
  function openDay() {
    history.replaceState(history.state, '', location.pathname + location.search);
    if (!PHONE.matches || !menu) return;
    var all = menu.querySelectorAll('.pf-coach-menu-list [data-psession], .pf-coach-menu-list a[href]');
    if (all.length !== 1) { if (all.length) dayPanel(); return; }
    if (all[0].dataset.psession) show(articleOf(all[0].dataset.psession), true); else goTo(all[0].href);
  }
  // the address names one session: « #seance-12 » (Santé's line of the day) opens it, « #ressenti » (a notification)
  // the one to rate — on its run's page once done; « #seance-du-jour », what the day holds
  function rateFromNotification() {
    if (location.hash === '#seance-du-jour') { openDay(); return; }
    var one = /^#seance-(\d+)$/.exec(location.hash);
    if (one) {
      history.replaceState(history.state, '', location.pathname + location.search);
      var asked = articleOf('s' + one[1]), link = asked && asked.querySelector('a.pf-cal-sopen');
      if (link) goTo(link.href); else if (asked && PHONE.matches) show(asked, true);
      return;
    }
    if (location.hash !== '#ressenti') return;
    var target = document.getElementById('ressenti');
    if (target && target.matches('a[href]')) {
      history.replaceState(history.state, '', location.pathname + location.search);
      goTo(target.href);
      return;
    }
    if (!PHONE.matches) return;
    var art = target && target.closest('.pf-cal-session');
    if (!art) return;
    show(art, true);
    target.scrollIntoView({ block: 'start' });
  }
  rateFromNotification();
  // back from a page opened inside a session (its activity, its race): that session is open again
  if (history.state && history.state.pfSheet && !sheet) {
    if (PHONE.matches && articleOf(history.state.pfSheet)) show(articleOf(history.state.pfSheet), false);
    else history.replaceState(null, '', location.href);
  }
  window.addEventListener('hashchange', rateFromNotification);

  // the address follows what the calendar shows: a page opened from here comes back to this day and this week
  function address() {
    var p = page(), at = p && p.getAttribute('data-at');
    if (at && history.replaceState && at !== location.pathname + location.search) history.replaceState(history.state, '', at);
  }
  document.addEventListener('htmx:afterSettle', function () {
    // « Déplacer » tapped in the open session: it closes, the days to choose from are in the calendar under it (owner,
    // 23 Dec 2026: « Quand je clique sur déplacer ça plante »: the calendar waited, hidden by the session)
    if (sheet && document.getElementById('coach-moving')) {
      hide();
      if (history.state && history.state.pfSheet && history.replaceState) history.replaceState(null, '', location.href);
    }
    address();
    if (sheet) {  // the swap of an action inside the open session: it stays open, as it is now
      var art = articleOf(sheet);
      if (art && PHONE.matches) {
        var id = sheet; show(art, false); sheet = id;
        // a change refused: said where it was asked, not on the page the session covers
        var refused = document.querySelector('.pf-cal-page > .pf-coach-error'), head = art.querySelector('.pf-cal-stitle');
        if (refused && head) { head.before(refused); art.querySelector('.pf-cal-sbody').scrollTop = 0; }
      }
      else {
        sheet = null; document.documentElement.classList.remove('pf-sheet-open');
        if (history.state && history.state.pfSheet && history.replaceState) history.replaceState(null, '', location.href);
      }
    }
    mark();
    var moving = document.getElementById('coach-moving');
    if (moving && !moving.dataset.seen) {
      moving.dataset.seen = '1';
      moving.scrollIntoView({ block: 'nearest' });
      if (!document.activeElement || document.activeElement === document.body) moving.focus({ preventScroll: true });
      return;
    }
    var pick = opened && PHONE.matches && wanted ? articleOf(wanted) : null;
    wanted = null;
    if (pick) { opened = false; openSession(pick); return; }
    if (opened && PHONE.matches && !moving) dayPanel();
    opened = false;
  });
  mark();

  // ── by hand: a session held, then dropped on another day ──
  var press = null, drag = null, quietUntil = 0, swipe = null;
  function words(s) { return s ? s.split(' ') : []; }
  function cellOf(el) { return el && el.closest ? el.closest('a.pf-cal-day[data-day]') : null; }
  function dropsOf(block, home) {
    var drops = new Map(), view = home.closest('.pf-cal-view');
    view.querySelectorAll('a.pf-cal-day[data-day]').forEach(function (cell) {
      var iso = cell.dataset.day, session = block;
      if (block.dataset.run) {  // a run outside the plan: the sessions of its week that may come to its day
        iso = block.dataset.run;
        session = cell === home ? null : Array.prototype.find.call(cell.querySelectorAll('[data-move]'), function (b) { return words(b.dataset.to).indexOf(iso) >= 0; });
        if (!session) return;
      } else if (words(block.dataset.to).indexOf(iso) < 0) return;
      drops.set(cell, { url: session.dataset.move, to: iso, warn: words(session.dataset.warn).indexOf(iso) >= 0 });
    });
    return drops;
  }
  function lift() {
    var p = press;
    press = null;
    clearTimeout(p.timer);
    var drops = dropsOf(p.block, p.cell);
    if (!drops.size) return false;
    var ghost = p.block.cloneNode(true), r = p.block.getBoundingClientRect();
    ['data-move', 'data-to', 'data-warn', 'data-run'].forEach(function (a) { ghost.removeAttribute(a); });
    ghost.classList.add('pf-cal-ghost');
    ghost.style.width = r.width + 'px';
    root.appendChild(ghost);
    drag = { id: p.id, type: p.type, cell: p.cell, block: p.block, drops: drops, over: null, ghost: ghost };
    swipe = null;
    p.block.classList.add('is-lifted');
    drops.forEach(function (d, cell) { cell.classList.add('is-drop'); if (d.warn) cell.classList.add('is-drop-warn'); });
    try { p.cell.setPointerCapture(p.id); } catch (_) { /* gone */ }
    follow(p.x, p.y);
    return true;
  }
  function follow(x, y) {
    var under = document.elementFromPoint(x, y), cell = cellOf(under);
    var over = cell && drag.drops.has(cell) ? cell : null;
    if (over !== drag.over) {
      if (drag.over) drag.over.classList.remove('is-over');
      if (over) over.classList.add('is-over');
      drag.over = over;
    }
    var g = drag.ghost;
    g.style.transform = 'translate(' + Math.round(Math.max(6, Math.min(innerWidth - g.offsetWidth - 6, x - g.offsetWidth / 2))) + 'px,' +
      Math.round(Math.max(6, y - g.offsetHeight - (drag.type === 'touch' ? 30 : 12))) + 'px) rotate(-2deg)';
  }
  function finish(cancel) {
    var d = drag;
    drag = null;
    if (!d) return;
    d.ghost.remove();
    d.block.classList.remove('is-lifted');
    d.drops.forEach(function (_, cell) { cell.classList.remove('is-drop', 'is-drop-warn', 'is-over'); });
    quietUntil = Date.now() + 500;  // the click that ends a drag opens no day
    if (cancel || !d.over || !window.htmx) return;
    var t = d.drops.get(d.over), p = page();
    var keep = {};
    p.querySelectorAll('.pf-cal-detail form input[type=hidden]').forEach(function (i) { if (['w', 'm', 'vue'].indexOf(i.name) >= 0) keep[i.name] = i.value; });
    keep.to = t.to;
    keep.back = t.to;
    window.htmx.ajax('POST', t.url, { source: d.over, target: '#coach-main', swap: 'outerHTML', values: keep });
  }
  root.addEventListener('pointerdown', function (event) {
    if (event.button > 0 || drag) return;
    var cell = cellOf(event.target);
    if (!cell) {
      var week = event.target.closest && event.target.closest('.pf-cal-week-view');
      if (week && event.pointerType === 'touch') swipe = { x: event.clientX, y: event.clientY, view: week };
      return;
    }
    if (event.pointerType === 'touch' && cell.closest('.pf-cal-week-view')) swipe = { x: event.clientX, y: event.clientY, view: cell.closest('.pf-cal-week-view') };
    var block = event.target.closest('[data-move], [data-run]');
    if (!block || !cell.contains(block)) return;
    press = { id: event.pointerId, type: event.pointerType, cell: cell, block: block, x: event.clientX, y: event.clientY, x0: event.clientX, y0: event.clientY };
    if (event.pointerType === 'touch') press.timer = setTimeout(function () { if (press && lift()) swipe = null; }, HOLD);
  });
  root.addEventListener('pointermove', function (event) {
    if (drag && event.pointerId === drag.id) { event.preventDefault(); follow(event.clientX, event.clientY); return; }
    if (!press || event.pointerId !== press.id) return;
    var dx = event.clientX - press.x0, dy = event.clientY - press.y0;
    press.x = event.clientX; press.y = event.clientY;
    if (press.type === 'touch') { if (Math.abs(dx) > SLOP || Math.abs(dy) > SLOP) { clearTimeout(press.timer); press = null; } return; }
    if (Math.abs(dx) > MOUSE || Math.abs(dy) > MOUSE) lift();
  });
  root.addEventListener('touchmove', function (event) { if (drag) event.preventDefault(); }, { passive: false });
  function up(event) {
    if (drag && event.pointerId === drag.id) { finish(event.type === 'pointercancel'); return; }
    if (press) { clearTimeout(press.timer); press = null; }
    if (swipe && event.type === 'pointerup') {
      var dx = event.clientX - swipe.x, dy = event.clientY - swipe.y;
      if (Math.abs(dx) > SWIPE && Math.abs(dx) > 2 * Math.abs(dy)) {
        // ‹ › of the view swiped: on the row of « Semaine | Mois » (.pf-cal-navs[data-for])
        var navs = root.querySelector('.pf-cal-navs[data-for="' + swipe.view.getAttribute('data-view') + '"]');
        var link = (navs || swipe.view).querySelector('[data-step="' + (dx < 0 ? 'next' : 'prev') + '"]');
        if (link && link.tagName === 'A') { quietUntil = Date.now() + 400; link.click(); }
      }
    }
    swipe = null;
  }
  root.addEventListener('pointerup', up);
  root.addEventListener('pointercancel', up);
  root.addEventListener('click', function (event) {
    var cell = cellOf(event.target);
    if (!cell) return;
    if (Date.now() < quietUntil) { event.preventDefault(); event.stopPropagation(); return; }
    // a session done, touched on a phone: its run's page, the one page it has (a wide screen opens the day beside)
    if (!PHONE.matches || event.metaKey || event.ctrlKey || event.shiftKey) return;
    var item = touched(event.target, cell), href = item && (item.dataset.href || item.dataset.event);
    if (!href) return;
    event.preventDefault(); event.stopPropagation();
    wanted = null;
    goTo(href);
  }, true);
  document.addEventListener('keydown', function (event) { if (event.key === 'Escape' && drag) finish(true); });
  // a link's own drag (the browser's) would take the pointer: the calendar's hand does
  root.addEventListener('dragstart', function (event) { if (cellOf(event.target)) event.preventDefault(); });
})();

/* Coaching › the plan's strip on a touch screen: no aiming (owner, iPhone, 19 Dec 2026: « il faut bien viser » — a
   bar is a few px wide on a long plan). A finger put anywhere on the strip takes the nearest bar, its bubble shown;
   sliding moves it bar to bar; lifting the finger opens that week (the bar's own link). A vertical move scrolls the
   page as ever (pan-y: the browser cancels the pointer). A mouse keeps its hover and its click. */
(function () {
  'use strict';
  var root = document.querySelector('.pf-coach');
  if (!root || root.dataset.strip) return;
  root.dataset.strip = '1';
  var held = null, quietUntil = 0;
  function nearest(strip, x) {
    var best = null, gap = Infinity;
    strip.querySelectorAll('.pf-cal-bar').forEach(function (bar) {
      var r = bar.getBoundingClientRect(), d = Math.abs(x - (r.left + r.width / 2));
      if (d < gap) { gap = d; best = bar; }
    });
    return best;
  }
  // a shown bubble stays inside the screen, whatever the plan's length and the screen's width (owner, iPhone,
  // 20 Dec 2026: the page slid sideways)
  function fit(bar) {
    var tip = bar && bar.querySelector('.pf-cal-tip');
    if (!tip) return;
    tip.style.removeProperty('--pf-tip-shift');
    var r = tip.getBoundingClientRect();
    if (!r.width) return;
    var lo = 8, hi = document.documentElement.clientWidth - 8;
    var dx = r.left < lo ? lo - r.left : (r.right > hi ? hi - r.right : 0);
    if (dx) tip.style.setProperty('--pf-tip-shift', Math.round(dx) + 'px');
  }
  function show(bar) {
    if (held && held.bar === bar) return;
    if (held && held.bar) held.bar.classList.remove('is-touched');
    held.bar = bar;
    if (bar) { bar.classList.add('is-touched'); fit(bar); }
  }
  root.addEventListener('mouseover', function (event) {
    var bar = event.target.closest && event.target.closest('.pf-cal-bar');
    if (bar) fit(bar);
  });
  root.addEventListener('focusin', function (event) {
    var bar = event.target.closest && event.target.closest('.pf-cal-bar');
    if (bar) fit(bar);
  });
  root.addEventListener('pointerdown', function (event) {
    if (event.pointerType === 'mouse' || !event.isPrimary) return;
    var strip = event.target.closest && event.target.closest('.pf-cal-strip');
    if (!strip) return;
    held = { strip: strip, bar: null };
    show(nearest(strip, event.clientX));
  });
  root.addEventListener('pointermove', function (event) {
    if (held && event.isPrimary) show(nearest(held.strip, event.clientX));
  });
  function end(event) {
    if (!held) return;
    var bar = held.bar;
    if (bar) bar.classList.remove('is-touched');
    held = null;
    if (event.type === 'pointerup' && bar) { quietUntil = Date.now() + 500; bar.click(); }
  }
  root.addEventListener('pointerup', end);
  root.addEventListener('pointercancel', end);
  // ── « Construire la séance » ──
  // A block opened starts at one repetition (left at « — » it is not part of the session); the duration is summed as
  // the server sums it (services/coaching_plan.custom_session), to the minute above.
  function num(form, name) { var f = form.elements[name]; return f ? parseInt(f.value, 10) || 0 : 0; }
  function total(form) {
    var s = 60 * (num(form, 'warm') + num(form, 'cool')), blocs = 0;
    for (var i = 1; i <= 4; i++) {
      var reps = num(form, 'reps_' + i);
      if (!reps) continue;
      blocs += 1;
      s += reps * num(form, 'effort_' + i) + (reps - 1) * num(form, 'recup_' + i);
    }
    if (blocs > 1) s += (blocs - 1) * num(form, 'pause');
    var out = form.querySelector('.pf-build-total');
    if (!out) return;
    var m = Math.ceil(s / 60);
    out.textContent = blocs ? 'Durée totale : ' + (m >= 60 ? Math.floor(m / 60) + 'h' + String(m % 60).padStart(2, '0') : m + ' min') : 'Ajoute au moins un bloc.';
  }
  root.addEventListener('toggle', function (event) {
    var more = event.target;
    if (!more.classList || !more.classList.contains('pf-build-more') || !more.open) return;
    var reps = more.querySelector('select[name^="reps_"]');
    if (reps && reps.value === '0') reps.value = '1';
    total(more.closest('form'));
  }, true);
  root.addEventListener('change', function (event) {
    var form = event.target.closest && event.target.closest('.pf-build');
    if (form) total(form);
  });
  root.addEventListener('toggle', function (event) {
    var fold = event.target;
    if (fold.open && fold.querySelector) fold.querySelectorAll('.pf-build').forEach(total);
  }, true);
  document.querySelectorAll('.pf-build').forEach(total);
  document.body.addEventListener('htmx:afterSwap', function () { document.querySelectorAll('.pf-build').forEach(total); });

  // ── « Modifier »: another type offers its own intensities, and either change gives the pace back to the plan ──
  root.addEventListener('change', function (event) {
    var kind = event.target.matches('[data-edit-kind]'), form = event.target.form;
    if (!form || !kind && !event.target.matches('[data-edit-level]')) return;
    var level = form.querySelector('[data-edit-level]'), pace = form.querySelector('[data-edit-pace]');
    if (kind) {
      var levels = event.target.selectedOptions[0].dataset.levels.split(' ');
      Array.prototype.forEach.call(level.options, function (o) { o.disabled = levels.indexOf(o.value) < 0; });
      level.value = levels[0];
    }
    if (!pace) return;
    pace.value = '';
    pace.disabled = form.querySelector('[data-edit-kind]').value === 'cotes';
  });

  // the tap's own click (on whatever bar or gap was under the finger) is the one already followed
  root.addEventListener('click', function (event) {
    if (event.isTrusted && Date.now() < quietUntil && event.target.closest && event.target.closest('.pf-cal-strip')) {
      event.preventDefault(); event.stopPropagation();
    }
  }, true);

  // ── « Une séance » (« + », a day's panel) opens the day's form in place when that day can take one, else the link
  // opens today's ──
  document.addEventListener('click', function (event) {
    var go = event.target.closest && event.target.closest('[data-add-session]');
    var add = go && document.getElementById('coach-add');
    if (!add) return;
    event.preventDefault();
    document.getElementById('coach-addmenu').open = false;
    add.open = true;
    add.scrollIntoView({ block: 'start', behavior: 'smooth' });
    var summary = add.querySelector('summary');
    if (summary) summary.focus({ preventScroll: true });
  });
})();

