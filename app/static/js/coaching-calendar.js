/* Coaching › the calendar (partials/coaching_main.html; docs/coaching.md › « Les écrans »).
   - « Semaine | Mois »: the choice is remembered on this device (localStorage, read before the page is drawn by
     coaching.html; without it the month on a wide screen, the week on a phone) and applied at once —
     both views are in the page. The links are the addresses without JavaScript.
   - The keyboard in the grid: one day in the tab order; the arrow keys move between the days (a row is a week in
     the month), Home / End go to the first and last day, Enter opens the day (the days are links).
   - A tap on a phone opens what it touches (owner, 23 Dec 2026: « C'est quoi le mieux en ux ? »): in the week, a
     session opens over the page, an event its page; a date, an empty day, any day of the month (its cells are too
     small to aim at a session) is chosen, and « + » acts on it. In the month the day's panel rises from the bottom
     with what the day holds (partials/coaching_day_menu.html, the same block as « + »), each one tap away;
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
  // `origin`: the page a session was opened from by its address (Santé's « Séance du jour »): « Retour » goes back there,
  // not to the calendar under it, never asked for (owner, 26 Dec 2026: « Je clique sur séance du jour depuis santé et
  // je reviens jatterie sur coaching »; docs/navigation.md)
  var PHONE = matchMedia('(max-width: 899px)'), sheet = null, origin = null;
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
    if (origin && origin.sid !== sheet) origin = null;
    if (push && history.pushState) history.pushState({ pfSheet: sheet }, '', location.href);
  }
  // opened by the address: from another page, no step is added to the history, whose way back is that page already
  function showAsked(art) {
    var from = window.paceforgeCameFrom;
    window.paceforgeCameFrom = null;
    if (!art) return;
    origin = from && window.paceforgeBackTo ? { sid: art.dataset.sid, url: from.url } : null;
    show(art, !origin);
    if (origin && history.replaceState) history.replaceState({ pfSheet: sheet }, '', location.href);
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
    if (origin && origin.sid === sheet) {
      var to = origin.url;
      origin = null;
      if (history.replaceState) history.replaceState(null, '', location.href);
      window.paceforgeBackTo(to);
      hide();
      return;
    }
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
  // The four things done with a day (« Une séance », « Un événement », « Je suis indisponible », « Faire une pause ») are
  // in « + » and nowhere else, on a phone as on a wide screen (owner, 26 Dec 2026: « ils sont à plusieurs endroit
  // uniformisé et met la ou c’est le plus pertinent »): a day tapped is chosen, and « + » names it. The panel of a
  // day only lists what the day holds, where the calendar cannot: the month, whose cells name nothing.
  function dayPanel() {
    if (!menu || !menu.querySelector('.pf-coach-menu-list > :not(.pf-coach-menu-none)')) return;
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
  // « Séance du jour » tapped (#seance-du-jour; owner, 25 Dec 2026): the day's one session opens. A day that holds several (a run
  // and « Renforcement ») is brought in sight in the week, each one tap away; the month, whose cells name nothing,
  // opens the day's list. A wide screen shows them beside the calendar.
  function openDay() {
    history.replaceState(history.state, '', location.pathname + location.search);
    if (!PHONE.matches || !menu) return;
    var all = menu.querySelectorAll('.pf-coach-menu-list [data-psession], .pf-coach-menu-list a[href]');
    if (all.length !== 1) {
      var day = all.length && shown() === 'semaine' && viewOf().querySelector('.pf-cal-day.is-selected');
      if (day) { day.scrollIntoView({ block: 'center' }); day.focus({ preventScroll: true }); }
      else dayPanel();
      return;
    }
    if (all[0].dataset.psession) showAsked(articleOf(all[0].dataset.psession)); else goTo(all[0].href);
  }
  // the address names one session: « #seance-12 » (Santé's line of the day) opens it, « #ressenti » (a notification)
  // the one to rate — on its run's page once done; « #seance-du-jour », what the day holds
  function rateFromNotification() {
    if (location.hash === '#seance-du-jour') { openDay(); return; }
    var one = /^#seance-(\d+)$/.exec(location.hash);
    if (one) {
      history.replaceState(history.state, '', location.pathname + location.search);
      var asked = articleOf('s' + one[1]), link = asked && asked.querySelector('a.pf-cal-sopen');
      if (link) goTo(link.href); else if (asked && PHONE.matches) showAsked(asked);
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
    showAsked(art);
    target.scrollIntoView({ block: 'start' });
  }
  rateFromNotification();
  window.paceforgeCameFrom = null;   // read once: a later tap in this page comes from nowhere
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
    if (drag && page()) {
      if (drag.sent) tidy();
      else if (drag.turning) { mark(); turned(); return; }
    }
    if (page()) arrived();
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
      // the days that take it in sight, above the dock
      var takes = viewOf().querySelector('.is-target'), whole = !takes || takes === viewOf().querySelector('.pf-cal-day');
      if (PHONE.matches) (whole ? viewOf() : takes).scrollIntoView({ block: 'start' });
      else if (takes) takes.scrollIntoView({ block: 'center' });
      if (!document.activeElement || document.activeElement === document.body) moving.focus({ preventScroll: true });
      return;
    }
    var pick = opened && PHONE.matches && wanted ? articleOf(wanted) : null;
    wanted = null;
    if (pick) { opened = false; openSession(pick); return; }
    if (opened && PHONE.matches && !moving && shown() === 'mois') dayPanel();
    opened = false;
  });
  mark();

  // ── by hand: a session held, then dropped on another day ──
  // What is seen while it is held is what the drop does: the block itself is under the finger, its place waits in
  // dotted lines on the day pointed at, and a session already there goes at once to the day left.
  var press = null, drag = null, quietUntil = 0, swipe = null;
  var EDGE = 80, FLIP = 500, CALM = matchMedia('(prefers-reduced-motion: reduce)');
  function words(s) { return s ? s.split(' ') : []; }
  function cellOf(el) { return el && el.closest ? el.closest('a.pf-cal-day[data-day]') : null; }
  function viewOf() { return page().querySelector('[data-view="' + shown() + '"].pf-cal-view'); }
  function glide(el, from, ms, done) {   // an element already at its new place comes from where it was
    if (!el.animate || CALM.matches) { if (done) done(); return; }
    var to = el.getBoundingClientRect(), move = el.animate([{ transform: 'translate(' + (from.left - to.left) + 'px,' + (from.top - to.top) + 'px)' }, { transform: 'none' }], { duration: ms, easing: 'cubic-bezier(.2,.8,.3,1)' });
    if (done) move.onfinish = move.oncancel = done;
  }
  function buzz() { try { if (navigator.vibrate) navigator.vibrate(10); } catch (_) { /* not here */ } }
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
  // another week brought while the session is held: the page « Déplacer » shows, its days are the server's
  function dropsThere() {
    var drops = new Map();
    viewOf().querySelectorAll('button.pf-cal-day.is-target').forEach(function (cell) {
      drops.set(cell, { url: drag.block.dataset.move, to: cell.value, warn: cell.classList.contains('is-warn') });
    });
    return drops;
  }
  // where each day is, once: the days stay put for the hand while their sessions trade places under it
  function measure() {
    drag.places = [];
    viewOf().querySelectorAll('.pf-cal-day').forEach(function (cell) {
      var r = cell.getBoundingClientRect();
      drag.places.push({ cell: cell, left: r.left - 3, right: r.right + 3, top: r.top + scrollY - 3, bottom: r.bottom + scrollY + 3 });
      if (cell !== drag.cell && !drag.drops.has(cell)) cell.classList.add('is-nodrop');
    });
    drag.drops.forEach(function (d, cell) { cell.classList.add('is-drop'); if (d.warn) cell.classList.add('is-drop-warn'); });
  }
  function slotOf() {
    var slot = drag.block.cloneNode(true);
    ['data-move', 'data-to', 'data-warn', 'data-trade', 'data-open'].forEach(function (a) { slot.removeAttribute(a); });
    slot.classList.add('is-lifted');
    return slot;
  }
  function unshow() {
    if (!drag.shown) return;
    drag.shown.added.forEach(function (el) { el.remove(); });
    drag.shown.hidden.forEach(function (el) { el.classList.remove('is-away'); });
    drag.shown = null;
  }
  function preview(cell) {
    unshow();
    if (!cell || cell === drag.cell || drag.block.dataset.run) return;
    var added = [], hidden = [], items = cell.querySelector('.pf-cal-items'), slot = slotOf();
    var other = drag.block.classList.contains('is-missed') ? null : items.querySelector('[data-trade]');
    if (other) {
      var from = other.getBoundingClientRect();
      other.before(slot);
      hidden.push(other);
      if (drag.held && drag.held.isConnected) {   // the day left is in sight: the other session goes there
        var goes = other.cloneNode(true);
        goes.removeAttribute('data-trade');
        drag.held.after(goes);
        hidden.push(drag.held);
        added.push(goes);
      } else {   // the day left is in another week: said on the block in hand, never under it
        var line = document.createElement('span');
        line.className = 'pf-cal-gives';
        line.textContent = other.querySelector('.pf-cal-word').textContent.trim() + ' → ' + drag.left;
        drag.ghost.appendChild(line);
        added.push(line);
      }
    } else {
      items.prepend(slot);
      items.querySelectorAll('.pf-cal-rest').forEach(function (el) { hidden.push(el); });
    }
    added.push(slot);
    hidden.forEach(function (el) { el.classList.add('is-away'); });
    drag.shown = { added: added, hidden: hidden, slot: slot };
    if (goes) glide(goes, from, 200);
  }
  // the weeks around, at the top of the screen under a finger (the days still to come are below), ‹ › themselves under a mouse: held there, the
  // calendar turns
  function flips() {
    var dock = drag.dock, view = shown(), navs = root.querySelector('.pf-cal-navs[data-for="' + view + '"]');
    drag.flip = null;
    drag.zones = [];
    dock.textContent = '';
    if (!navs || drag.block.dataset.run) return;
    ['prev', 'next'].forEach(function (step) {
      var link = navs.querySelector('a[data-step="' + step + '"]');
      // before today's week, nothing takes a session
      if (!link || (step === 'prev' && !navs.querySelector('.pf-coach-todaybtn'))) return;
      var el = link;
      if (drag.type === 'touch') {
        el = document.createElement('span');
        el.innerHTML = link.innerHTML;
        el.insertAdjacentText(step === 'prev' ? 'beforeend' : 'afterbegin', link.getAttribute('aria-label'));
        dock.appendChild(el);
      }
      drag.zones.push({ el: el, url: link.getAttribute('hx-get') });
    });
  }
  function ask(verb, url, values) {
    var said = window.htmx.ajax(verb, url, { source: root, target: '#coach-main', swap: 'outerHTML', values: values || {} });
    if (said && said.catch) said.catch(function () { /* the events below put the session back */ });
  }
  function turn() {
    var id = (drag.block.dataset.open || '').slice(1), url = new URL(drag.flip.url, location.href);
    url.searchParams.set('move', id);
    unshow();
    drag.over = null;
    drag.turning = true;
    drag.turned = true;
    drag.spent = true;   // one hold, one week: the hand leaves the button before the next
    page().classList.add('is-loading');
    ask('GET', url.pathname + url.search);
  }
  function turned() {   // the week asked is here, the session still held
    drag.turning = false;
    drag.held = viewOf().querySelector('.pf-cal-item.is-lifted');
    drag.cell = drag.held && drag.held.closest('.pf-cal-day');
    drag.drops = dropsThere();
    measure();
    flips();
    follow(drag.x, drag.y);
  }
  function lift() {
    var p = press;
    press = null;
    clearTimeout(p.timer);
    var drops = dropsOf(p.block, p.cell);
    if (!drops.size) return false;
    var r = p.block.getBoundingClientRect(), copy = p.block.cloneNode(true), ghost = document.createElement('div');
    ['data-move', 'data-to', 'data-warn', 'data-run', 'data-trade', 'data-open'].forEach(function (a) { copy.removeAttribute(a); });
    // one missed is planned again where it is put
    if (copy.classList.contains('is-missed')) { copy.classList.remove('is-missed'); copy.classList.add('is-planned'); }
    var small = p.cell.closest('.pf-cal-month') && PHONE.matches;
    ghost.className = 'pf-cal-ghost ' + (small ? 'is-small' : p.cell.closest('.pf-cal-month') ? 'pf-cal-month' : 'pf-cal-week');
    if (small && p.block.dataset.what) copy.textContent = p.block.dataset.what;   // a mark of a few px says nothing under a finger
    ghost.appendChild(copy);
    if (!small) { ghost.style.width = r.width + 'px'; ghost.style.left = r.left + 'px'; ghost.style.top = r.top + 'px'; }
    root.appendChild(ghost);
    var dock = document.createElement('div');
    dock.className = 'pf-cal-dock pf-cal-flips is-hand';
    dock.setAttribute('aria-hidden', 'true');
    root.appendChild(dock);
    drag = { id: p.id, type: p.type, cell: p.cell, block: p.block, held: p.block, drops: drops, over: null, ghost: ghost, dock: dock, small: small,
      x: p.x, y: p.y, x0: p.x0, y0: p.y0, from: page().dataset.at, zones: [],
      left: p.cell.querySelector('.pf-cal-date').textContent.trim().replace(/\s+/g, ' ') };
    swipe = null;
    root.classList.add('is-dragging');
    p.block.classList.add('is-lifted');
    measure();
    flips();
    buzz();
    if (p.type !== 'touch') try { p.cell.setPointerCapture(p.id); } catch (_) { /* gone */ }
    follow(p.x, p.y);
    requestAnimationFrame(roll);
    return true;
  }
  function follow(x, y) {
    var g = drag.ghost;
    drag.x = x; drag.y = y;
    if (drag.small) g.style.transform = 'translate(' + Math.round(Math.max(6, Math.min(innerWidth - g.offsetWidth - 6, x - g.offsetWidth / 2))) + 'px,' + Math.round(Math.max(6, y - g.offsetHeight - 34)) + 'px)';
    else g.style.transform = 'translate(' + Math.round(x - drag.x0) + 'px,' + Math.round(y - drag.y0) + 'px)';
    if (drag.turning) return;
    var far = Math.max(Math.abs(x - drag.x0), Math.abs(y - drag.y0)) > 24;   // picked up right there is not held there
    var flip = far && drag.zones.find(function (z) {
      var r = z.el.getBoundingClientRect();
      return x >= r.left && x <= r.right && y >= r.top - 4 && y <= r.bottom + 4;
    }) || null;
    if (!flip) drag.spent = false;
    if (flip !== drag.flip) {
      if (drag.flip) drag.flip.el.classList.remove('is-flipping');
      if (flip && !drag.spent) flip.el.classList.add('is-flipping');
      drag.flip = flip;
      drag.since = Date.now();
    }
    var at = flip ? null : drag.places.find(function (p) { return x >= p.left && x <= p.right && y + scrollY >= p.top && y + scrollY <= p.bottom; });
    var over = at && drag.drops.has(at.cell) ? at.cell : null;
    if (over === drag.over) return;
    if (drag.over) drag.over.classList.remove('is-over');
    if (over) { over.classList.add('is-over'); buzz(); }
    drag.over = over;
    preview(over);
  }
  // near the top or the foot of the screen the page scrolls by itself, as far as the days go
  function roll() {
    if (!drag || drag.sent) return;
    if (drag.flip && !drag.turning && !drag.spent && Date.now() - drag.since > FLIP) turn();
    else if (!drag.turning && !drag.flip && drag.places.length) {
      var bar = document.querySelector('.pf-tabbar'), foot = bar && bar.getClientRects().length ? bar.getBoundingClientRect().top : innerHeight;
      var head = drag.dock.childElementCount ? drag.dock.getBoundingClientRect().bottom : 60, step = 0;
      var first = drag.places[0].top - scrollY, last = drag.places[drag.places.length - 1].bottom - scrollY;
      // only once the hand goes that way: a session picked up near an edge stays where it is
      if (drag.y > drag.y0 + 10 && drag.y > foot - EDGE && last > foot - 8) step = Math.min(12, (drag.y - foot + EDGE) / 6, last - foot + 8);
      else if (drag.y < drag.y0 - 10 && drag.y < head + EDGE && first < head + 8) step = -Math.min(12, (head + EDGE - drag.y) / 6, head + 8 - first);
      if (Math.abs(step) >= 1) { scrollBy(0, step); follow(drag.x, drag.y); }
    }
    requestAnimationFrame(roll);
  }
  // the hand is empty: the page as it was, or as the answer drew it
  function tidy() {
    var d = drag;
    if (!d) return;
    unshow();
    drag = null;
    d.ghost.remove();
    d.dock.remove();
    d.zones.forEach(function (z) { z.el.classList.remove('is-flipping'); });
    d.block.classList.remove('is-lifted');
    d.places.forEach(function (p) { p.cell.classList.remove('is-drop', 'is-drop-warn', 'is-over', 'is-nodrop'); });
    root.classList.remove('is-dragging');
  }
  function land(place, done) {   // the block goes to its place, wherever the hand let it go
    var g = drag.ghost, was = g.getBoundingClientRect(), to = place && place.isConnected && !drag.small && place.getBoundingClientRect();
    if (!to || !to.width) { g.style.opacity = '0'; if (done) done(); return; }
    g.classList.add('is-landing');
    g.style.left = to.left + 'px'; g.style.top = to.top + 'px'; g.style.width = to.width + 'px'; g.style.transform = 'none';
    glide(g, was, 180, done);
  }
  function finish(cancel) {
    var d = drag;
    if (!d || d.sent) return;
    quietUntil = Date.now() + 500;  // the click that ends a drag opens no day
    d.sent = true;
    var t = !cancel && !d.turning && d.over && window.htmx ? d.drops.get(d.over) : null;
    if (!t) {
      unshow();
      if (d.turned && window.htmx) {   // let go in another week: back to the one it came from
        d.ghost.style.opacity = '0';
        var at = d.from.split('?'), kept = new URLSearchParams(at[1] || '');
        if (!kept.has('jour')) kept.set('jour', page().dataset.today);
        ask('GET', at[0] + '/calendar?' + kept);
      } else land(d.held, function () { if (drag === d) tidy(); });
      return;
    }
    land(d.shown && d.shown.slot);
    var keep = {};
    page().querySelectorAll('.pf-cal-detail form input[type=hidden], .pf-cal > form input[type=hidden]').forEach(function (i) { if (['w', 'm', 'vue'].indexOf(i.name) >= 0) keep[i.name] = i.value; });
    keep.to = t.to;
    keep.back = t.to;
    ask('POST', t.url, keep);
  }
  // no answer: the session goes back to its day
  ['htmx:responseError', 'htmx:sendError', 'htmx:timeout'].forEach(function (name) {
    document.addEventListener(name, function () {
      if (!drag || !(drag.sent || drag.turning)) return;
      if (drag.turning) { drag.turning = false; drag.sent = true; }
      tidy();
    });
  });
  // a session just moved: its block marked a moment, the line that says where it went gone after a few seconds
  function arrived() {
    var line = document.getElementById('coach-undo');
    if (!line || line.dataset.seen) return;
    line.dataset.seen = '1';
    var block = viewOf().querySelector('[data-open="' + line.dataset.moved + '"]');
    if (block) {
      var r = block.getBoundingClientRect();
      if (r.top < 60 || r.bottom > innerHeight - 90) block.scrollIntoView({ block: 'center', behavior: CALM.matches ? 'auto' : 'smooth' });
      block.classList.add('is-landed');
    }
    (function leave() {
      setTimeout(function () { if (line.matches(':hover, :focus-within')) leave(); else line.remove(); }, 7000);
    })();
  }
  // a finger keeps its own element for the whole gesture, even once another week took its place in the page: its
  // moves are read there (the page's own listeners would no longer hear them)
  function hold(el) {
    function move(event) {
      if (!drag || drag.type !== 'touch') return;
      if (event.cancelable) event.preventDefault();
      if (!drag.sent) follow(event.touches[0].clientX, event.touches[0].clientY);
    }
    function end(event) {
      el.removeEventListener('touchmove', move); el.removeEventListener('touchend', end); el.removeEventListener('touchcancel', end);
      if (!drag || drag.type !== 'touch') return;
      if (event.cancelable) event.preventDefault();
      finish(event.type === 'touchcancel');
    }
    el.addEventListener('touchmove', move, { passive: false });
    el.addEventListener('touchend', end);
    el.addEventListener('touchcancel', end);
  }
  // Android's long press would open the link's own menu and take the finger
  root.addEventListener('contextmenu', function (event) { if (drag || (press && press.type === 'touch')) event.preventDefault(); });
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
    if (event.pointerType === 'touch') {
      hold(event.target);
      press.timer = setTimeout(function () { if (press && lift()) swipe = null; }, HOLD);
    }
  });
  root.addEventListener('pointermove', function (event) {
    if (drag) {
      if (event.pointerId === drag.id && drag.type !== 'touch' && !drag.sent) { event.preventDefault(); follow(event.clientX, event.clientY); }
      return;
    }
    if (!press || event.pointerId !== press.id) return;
    var dx = event.clientX - press.x0, dy = event.clientY - press.y0;
    press.x = event.clientX; press.y = event.clientY;
    if (press.type === 'touch') { if (Math.abs(dx) > SLOP || Math.abs(dy) > SLOP) { clearTimeout(press.timer); press = null; } return; }
    if (Math.abs(dx) > MOUSE || Math.abs(dy) > MOUSE) lift();
  });
  root.addEventListener('touchmove', function (event) { if (drag) event.preventDefault(); }, { passive: false });
  function up(event) {
    if (drag) { if (event.pointerId === drag.id && drag.type !== 'touch') finish(event.type === 'pointercancel'); return; }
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
  // An effort is seconds or « m400 » (a distance: at the pace typed, else the athlete's own for its intensity,
  // data-paces); a row « + » is chained to the row before, in the same repetition (its last recovery: between two).
  function typedPace(text) {
    var m = /^\s*(\d{1,2})[:’'](\d{2})\s*$/.exec(text || '');
    return m ? 60 * parseInt(m[1], 10) + parseInt(m[2], 10) : parseInt(text, 10) || 0;
  }
  function effortSeconds(form, i, paces) {
    var f = form.elements['effort_' + i], raw = f ? f.value : '';
    if (raw.charAt(0) !== 'm') return parseInt(raw, 10) || 0;
    var pace = form.elements['pace_' + i], level = form.elements['level_' + i];
    var perKm = typedPace(pace ? pace.value : '') || paces[level ? level.value : '3'] || 285;
    return Math.round(parseInt(raw.slice(1), 10) * perKm / 1000);
  }
  function total(form) {
    var s = 60 * (num(form, 'warm') + num(form, 'cool')), blocs = [], paces = {};
    try { paces = JSON.parse(form.dataset.paces || '{}'); } catch (e) { paces = {}; }
    for (var i = 1; form.elements['reps_' + i]; i++) {
      var raw = form.elements['reps_' + i].value, reps = parseInt(raw, 10) || 0;
      if (!reps && raw !== '+') continue;
      var part = { s: effortSeconds(form, i, paces), r: num(form, 'recup_' + i) };
      if (raw === '+' && blocs.length) blocs[blocs.length - 1].parts.push(part);
      else if (reps) blocs.push({ reps: reps, parts: [part] });
    }
    blocs.forEach(function (b) {
      var last = b.parts[b.parts.length - 1].r, one = -last;
      b.parts.forEach(function (p) { one += p.s + p.r; });
      s += b.reps * one + (b.reps - 1) * last;
    });
    blocs = blocs.length;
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
  root.addEventListener('input', function (event) {
    var form = event.target.name && event.target.name.indexOf('pace_') === 0 && event.target.closest('.pf-build');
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

  // ── « Une séance » (« + ») opens the day's form in place when that day can take one, else the link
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

