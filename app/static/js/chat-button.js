/* The chat's floating button (base.html; owner, 24 Dec 2026: « l'icone pour discuter devrait être flottant et dispo
   parrtout », then « sur le plan le coaching ou les courses non ? »), at the same place on every page of the two.
   - It must cover nothing one is reading: aside while the page, or a session opened full screen, goes down; back at the
     first move up, and at the end.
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
  // Santé and the activities' list replace one another without a new page (tab-navigation.js): never on Santé
  document.addEventListener('pf:tabchange', function () {
    button.hidden = !/^\/(coaching|activit|simulator)/.test(location.pathname);
    button.classList.remove('is-aside');
  });
  // a session opened or closed: the button is there, whatever the page behind it did
  document.addEventListener('click', function (event) {
    if (event.target.closest && event.target.closest('[data-sopen], [data-sclose], .pf-cal-day')) button.classList.remove('is-aside');
  });
})();
