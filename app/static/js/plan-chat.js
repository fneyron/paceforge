/* « Discuter de mon plan », a chat (templates/plan_chat.html): the message sent shows at once with the answer's three dots,
   the newest exchange stays in view, and the page keeps to what the phone's keyboard leaves free. Without this script the
   form still posts and the page comes back with the answer on its way. */
(function () {
  'use strict';
  var page = document.querySelector('.pf-chat-page.is-on'), form = document.getElementById('chat-form');
  if (!page || !form) return;
  var field = document.getElementById('chat-text'), button = form.querySelector('button'), sent = '';

  function chat() { return document.getElementById('chat'); }
  function waiting() { return !!chat().querySelector('.is-waiting'); }
  function ready() { button.disabled = waiting() || !field.value.trim(); }
  // down to the end, unless the answer is taller than the screen: its question then stays at the top
  function end() {
    var box = chat(), mine = box.querySelectorAll('.pf-chat-msg.is-mine'), last = mine[mine.length - 1];
    var bottom = box.scrollHeight - box.clientHeight;
    box.scrollTop = last ? Math.min(bottom, last.offsetTop - box.offsetTop - 8) : bottom;
  }

  // ── the room left by the keyboard (iOS covers the page with it instead of shrinking it) ──
  var view = window.visualViewport;
  function fit() {
    if (!view || view.scale > 1.01) return;
    var typing = window.innerHeight - view.height > 120;
    page.classList.toggle('is-typing', typing);
    page.style.setProperty('--pf-chat-top', typing ? view.offsetTop + 'px' : '0px');
    page.style.setProperty('--pf-chat-h', typing ? view.height + 'px' : '100dvh');
  }
  if (view) {
    view.addEventListener('resize', function () { fit(); end(); });
    view.addEventListener('scroll', fit);
  }

  // ── a message on its way ──
  function bubble(kind) {
    var li = document.createElement('li'), p = document.createElement('p');
    li.className = 'pf-chat-msg is-sending ' + kind;
    p.className = 'pf-chat-text';
    li.appendChild(p);
    return li;
  }
  function show(text) {
    var box = chat(), log = box.querySelector('.pf-chat-log'), mine = bubble('is-mine'), dots = bubble('is-waiting');
    box.querySelectorAll('.pf-chat-starters, .pf-coach-error').forEach(function (e) { e.remove(); });
    mine.firstChild.textContent = text;
    dots.firstChild.innerHTML = '<i class="pf-chat-dots" aria-hidden="true"><b></b><b></b><b></b></i>';
    page.querySelectorAll('.pf-chat-about, .pf-chat-about-t').forEach(function (e) { e.remove(); });
    log.appendChild(mine);
    log.appendChild(dots);
    end();
  }
  function back(text) { if (text && !field.value.trim()) field.value = text; }

  document.body.addEventListener('htmx:beforeRequest', function (e) {
    var from = e.detail.elt;
    if (from !== form && !from.matches('.pf-chat-starters')) return;
    if (from === form && button.disabled) { e.preventDefault(); return; }
    var by = e.detail.requestConfig.parameters;
    sent = String((by.get ? by.get('text') : by.text) || '').trim();
    if (!sent) return;
    // sent from a session's own buttons: the start of a message on it is no longer to finish
    if (from === form || (from.matches('.pf-chat-about') && field.value === field.defaultValue)) field.value = '';
    show(sent);
    ready();
  });
  document.body.addEventListener('htmx:afterSwap', function () {
    back(chat().getAttribute('data-draft'));
    ready();
    end();
  });
  ['htmx:sendError', 'htmx:responseError', 'htmx:timeout'].forEach(function (name) {
    document.body.addEventListener(name, function (e) {
      if (e.detail.elt !== form && !e.detail.elt.matches('.pf-chat-starters')) return;
      chat().querySelectorAll('.is-sending').forEach(function (li) { li.remove(); });
      back(sent);  // (app.js says that it did not go)
      ready();
      end();
    });
  });

  field.addEventListener('input', ready);
  // Enter sends on a computer, a new line on a phone
  field.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
    if (!window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;
    e.preventDefault();
    if (!button.disabled) form.requestSubmit();
  });
  // the button never takes the focus: the keyboard stays open
  button.addEventListener('pointerdown', function (e) { e.preventDefault(); });
  var more = page.querySelector('.pf-chat-more');
  document.addEventListener('click', function (e) { if (more.open && !more.contains(e.target)) more.open = false; });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && more.open) { more.open = false; more.querySelector('summary').focus(); }
  });

  fit();
  ready();
  end();
  if (window.matchMedia('(hover: hover) and (pointer: fine)').matches || field.value) {
    field.focus({ preventScroll: true });
    field.setSelectionRange(field.value.length, field.value.length);
  }
})();
