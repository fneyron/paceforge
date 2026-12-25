/* A setting answers the finger, not the server (owner, 25 Dec 2026: « Quand je clique sur matin ça met trop de temps à
   charger »; docs/navigation.md › « Un réglage répond au doigt »).
   A form marked data-pf-save holds one choice whose page shows it by itself: a chip, a list, a switch. It is shown at
   once and sent behind; the page is not drawn again. Several taps in a row: one request at a time, the last choice
   last, none lost. Not kept (refused, signed out, no network): said, and the page read again shows what is true.
   The server answers 204 (app/quick_save.py). */
(function () {
  'use strict';
  if (window.pfSave) return;
  var slots = new Map(), PATIENCE_MS = 45000;
  function wait(ms) { return new Promise(function (done) { setTimeout(done, ms); }); }

  // the site being replaced by its next version answers 502 to 504 for a few seconds: the same choice, sent again
  async function post(action, data) {
    for (var began = Date.now(); ; await wait(1500)) {
      var answer = await fetch(action, { method: 'POST', body: data, credentials: 'same-origin', keepalive: true,
        headers: { 'X-PF-Save': '1', Accept: 'text/html' } });
      if (![502, 503, 504].includes(answer.status) || Date.now() - began > PATIENCE_MS) return answer.status === 204;
    }
  }
  function lost(form) {
    window.pfToast?.('Impossible d’enregistrer. Réessaie.');
    if (!form.isConnected) return;   // left since: read again when it is shown again
    if (window.paceforgeTabs?.eligible(location.href)) window.paceforgeTabs.reload();
    else setTimeout(function () { location.reload(); }, 2500);   // the message read first
  }
  async function run(slot, form, action) {
    slot.running = true;
    try {
      while (slot.data) {
        var data = slot.data; slot.data = null;
        if (!await post(action, data) && !slot.data) { lost(form); return; }
      }
      window.paceforgeTabs?.saved();
    } catch (_) { slot.data = null; lost(form); }
    finally { slot.running = false; }
  }
  window.pfSave = function (form, submitter) {
    var boxes = form.querySelectorAll('input[type=checkbox]');
    // none left means all of them (« Quand peux-tu courir ? »): shown as such
    if (boxes.length && !form.querySelector('input[type=checkbox]:checked')) boxes.forEach(function (b) { b.checked = true; });
    var data = new URLSearchParams(new FormData(form)), action = form.getAttribute('action');
    if (submitter?.name) data.append(submitter.name, submitter.value);
    var kind = form.querySelector('input[type=hidden][name=kind]'), key = action + '|' + (kind ? kind.value : '');
    var slot = slots.get(key) || {}; slots.set(key, slot);
    slot.data = data;
    window.paceforgeTabs?.invalidate();   // a page opened meanwhile is read from the server
    if (!slot.running) void run(slot, form, action);
  };

  document.addEventListener('change', function (event) {
    var form = event.target.form;
    if (form?.hasAttribute('data-pf-save')) window.pfSave(form);
  });
  // before the page's own way of sending a form (tab-navigation.js)
  document.addEventListener('submit', function (event) {
    var form = event.target, button = event.submitter || form.querySelector('[role=switch]');
    if (!form.hasAttribute('data-pf-save') || !button || button.getAttribute('role') !== 'switch') return;
    event.preventDefault();
    window.pfSave(form, button);
    var on = button.value === 'on';
    button.setAttribute('aria-checked', String(on));
    button.value = on ? 'off' : 'on';
  }, true);
})();
