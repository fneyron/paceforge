/* « Discuter de mon plan », a chat (templates/plan_chat.html): the message sent shows at once with the answer's three dots,
   the newest exchange stays in view, and the page keeps to what the phone's keyboard leaves free. Without this script the
   form still posts and the page comes back with the answer on its way.
   The same chat opens over the page it is asked from (chat-button.js), which calls pfPlanChat on what it fetched;
   `signal` ends the listeners of a chat closed. */
window.pfPlanChat = function (page, signal) {
  'use strict';
  function on(target, name, act, options) { target.addEventListener(name, act, Object.assign({ signal: signal }, options)); }
  closing(page, on);
  var form = page.querySelector('#chat-form');
  if (!form) return;   // the consent, not given yet
  var field = document.getElementById('chat-text'), button = document.getElementById('chat-send'), sent = '';
  var input = document.getElementById('chat-file'), joined = document.getElementById('chat-joined'), sending = false;
  var FILE_TEXT = 'Voici le planning de mon club. Adapte mon plan.', MAX = 4 * 1024 * 1024, EDGE = 1600;

  function chat() { return document.getElementById('chat'); }
  function waiting() { return !!chat().querySelector('.is-waiting'); }
  function ready() { button.disabled = waiting() || !(field.value.trim() || input.files.length); }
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
    on(view, 'resize', function () { fit(); end(); });
    on(view, 'scroll', fit);
  }

  // ── the club's planning: a picture made small here, without its place (a canvas keeps none), or a PDF ──
  // An iPhone app that does not say why it would use the camera is closed by iOS when « Prendre une photo » is touched:
  // until its next version, its menu opens the files only (a capture kept in « Fichiers », a PDF)
  if (window.ReactNativeWebView && /iPhone|iPad|iPod|Macintosh/.test(navigator.userAgent) && !window.paceforgeNativeCamera) {
    input.setAttribute('accept', 'application/pdf,application/octet-stream');
  }
  function leave() {
    input.value = '';
    joined.hidden = true;
    joined.querySelector('span').textContent = '';
    ready();
  }
  function put(file, name, picture) {
    var held = new DataTransfer(), box = joined.querySelector('span');
    held.items.add(file);
    input.files = held.files;
    box.textContent = '';
    if (picture) box.appendChild(picture);
    joined.querySelector('b').textContent = name;
    joined.hidden = false;
    ready();
    end();
  }
  function small(file) {
    return new Promise(function (done, failed) {
      var url = URL.createObjectURL(file), img = new Image();
      img.onerror = function () { URL.revokeObjectURL(url); failed(); };
      img.onload = function () {
        var k = Math.min(1, EDGE / Math.max(img.naturalWidth, img.naturalHeight)), c = document.createElement('canvas');
        c.width = Math.max(1, Math.round(img.naturalWidth * k));
        c.height = Math.max(1, Math.round(img.naturalHeight * k));
        var pen = c.getContext('2d');
        pen.fillStyle = '#fff';   // a capture's transparent parts, black in a JPEG
        pen.fillRect(0, 0, c.width, c.height);
        pen.drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        c.toBlob(function (blob) { if (blob) done({ blob: blob, canvas: c }); else failed(); }, 'image/jpeg', 0.86);
      };
      img.src = url;
    });
  }
  function join(file) {
    if (!file) return;
    if (file.type === 'application/pdf' || /\.pdf$/i.test(file.name)) {
      if (file.size > MAX) { leave(); window.pfToast('Ce PDF est trop lourd : 4 Mo au plus.'); return; }
      put(file, file.name || 'PDF');
      return;
    }
    small(file).then(function (made) {
      put(new File([made.blob], 'photo.jpg', { type: 'image/jpeg' }), 'Photo', made.canvas);
    }, function () { leave(); window.pfToast('Ce fichier ne s’ouvre pas. Envoie une photo ou un PDF.'); });
  }
  input.addEventListener('change', function () { if (input.files.length) join(input.files[0]); else leave(); });
  joined.querySelector('button').addEventListener('click', leave);
  // a capture pasted, or a file dropped on the conversation
  field.addEventListener('paste', function (e) {
    var file = e.clipboardData && e.clipboardData.files[0];
    if (file) { e.preventDefault(); join(file); }
  });
  on(page, 'dragover', function (e) { e.preventDefault(); });
  on(page, 'drop', function (e) {
    if (e.dataTransfer && e.dataTransfer.files[0]) { e.preventDefault(); join(e.dataTransfer.files[0]); }
  });

  // ── a message on its way ──
  function bubble(kind) {
    var li = document.createElement('li'), p = document.createElement('p');
    li.className = 'pf-chat-msg is-sending ' + kind;
    p.className = 'pf-chat-text';
    li.appendChild(p);
    return li;
  }
  function show(text, file) {
    var box = chat(), log = box.querySelector('.pf-chat-log'), mine = bubble('is-mine'), dots = bubble('is-waiting');
    box.querySelectorAll('.pf-chat-starters, .pf-coach-error').forEach(function (e) { e.remove(); });
    mine.firstChild.textContent = text;
    if (file) {
      var tag = document.createElement('p');
      tag.className = 'pf-chat-file';
      tag.textContent = file;
      mine.insertBefore(tag, mine.firstChild);
    }
    dots.firstChild.innerHTML = '<i class="pf-chat-dots" aria-hidden="true"><b></b><b></b><b></b></i>';
    page.querySelectorAll('.pf-chat-about, .pf-chat-about-t').forEach(function (e) { e.remove(); });
    log.appendChild(mine);
    log.appendChild(dots);
    end();
  }
  function back(text) { if (text && !field.value.trim()) field.value = text; }

  on(document.body, 'htmx:beforeRequest', function (e) {
    var from = e.detail.elt;
    if (from !== form && !from.matches('.pf-chat-starters')) return;
    if (from === form && button.disabled) { e.preventDefault(); return; }
    var by = e.detail.requestConfig.parameters;
    sent = String((by.get ? by.get('text') : by.text) || '').trim();
    var file = from === form && input.files.length ? (input.files[0].type === 'image/jpeg' ? 'Photo' : 'PDF') : '';
    var typed = sent;
    sent = sent || (file ? FILE_TEXT : '');
    if (!sent) return;
    sending = !!file;
    // sent from a session's own buttons: the start of a message on it is no longer to finish
    if (from === form || (from.matches('.pf-chat-about') && field.value === field.defaultValue)) field.value = '';
    show(sent, file);
    sent = typed;
    if (file) joined.hidden = true;   // (kept until it has gone: a failure shows it again)
    ready();
  });
  on(document.body, 'htmx:afterSwap', function (e) {
    if (!page.contains(e.target)) return;   // (the plan under it, refreshed)
    back(chat().getAttribute('data-draft'));
    if (sending) {
      sending = false;
      if (chat().querySelector('.pf-coach-error')) joined.hidden = false; else leave();
    }
    ready();
    end();
  });
  ['htmx:sendError', 'htmx:responseError', 'htmx:timeout'].forEach(function (name) {
    on(document.body, name, function (e) {
      if (e.detail.elt !== form && !e.detail.elt.matches('.pf-chat-starters')) return;
      chat().querySelectorAll('.is-sending').forEach(function (li) { li.remove(); });
      if (sending) { sending = false; joined.hidden = false; }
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
  fit();
  ready();
  end();
  if (window.matchMedia('(hover: hover) and (pointer: fine)').matches || field.value) {
    field.focus({ preventScroll: true });
    field.setSelectionRange(field.value.length, field.value.length);
  }

  // closed by its cross, Escape or a slide down; its menu by a touch elsewhere
  function closing(page, on) {
    var more = page.querySelector('.pf-chat-more');
    on(document, 'click', function (e) { if (more && more.open && !more.contains(e.target)) more.open = false; });
    on(window, 'keydown', function (e) {
      if (e.key !== 'Escape' || e.isComposing) return;
      var over = !!page.closest('.pf-chat-over');
      if (over && !page.contains(document.activeElement) && document.activeElement !== document.body) return;   // beside the plan, on a computer
      if (over) e.stopPropagation();   // (an open session under it stays open)
      var field = page.querySelector('#chat-text'), input = page.querySelector('#chat-file');
      if (more && more.open) { more.open = false; more.querySelector('summary').focus(); }
      else if (!field || (!field.value.trim() && !input.files.length)) shut.click();
    }, { capture: true });

    // ── closed by a slide down, from its head, or from the messages when they all fit (longer, they scroll) ──
    var shut = page.querySelector('.pf-chat-close'), pull = null, top = null, still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    function rest() {
      page.style.transition = still ? '' : 'transform .2s ease-out';
      page.style.transform = '';
      setTimeout(function () { page.style.transition = ''; }, 220);
    }
    on(page, 'touchstart', function (e) {
      var box = page.querySelector('.pf-chat'), t = e.touches[0], head = e.target.closest('.pf-chat-head');
      var list = box && box.contains(e.target);
      var from = head ? !e.target.closest('details[open]') : list && box.scrollHeight <= box.clientHeight + 1;
      top = list && box.scrollTop <= 0 ? t.clientY : null;
      pull = from && e.touches.length === 1 && t.clientX > 24 ? { x: t.clientX, y: t.clientY, at: Date.now(), dy: 0 } : null;   // (the left edge is back.js's)
    }, { passive: true });
    on(page, 'touchmove', function (e) {
      // nothing left to scroll up to: the page under the chat, or the app's pull to refresh, must not take the gesture
      if (top !== null && e.touches[0].clientY > top && e.cancelable) e.preventDefault();
      if (!pull) return;
      var t = e.touches[0], dy = t.clientY - pull.y;
      if (!pull.on) {
        if (Math.abs(t.clientX - pull.x) > 10 && Math.abs(t.clientX - pull.x) > dy || dy < -6) { pull = null; return; }
        if (dy > 0 && e.cancelable) e.preventDefault();   // (the app's pull to refresh)
        if (dy < 8) return;
        pull.on = true;
        if (page.contains(document.activeElement)) document.activeElement.blur();
      }
      if (e.cancelable) e.preventDefault();
      pull.dy = Math.max(0, dy);
      page.style.transform = 'translateY(' + pull.dy + 'px)';
    }, { passive: false });
    ['touchend', 'touchcancel'].forEach(function (name) {
      on(page, name, function (e) {
        var p = pull;
        pull = null;
        if (!p || !p.on) return;
        var fast = p.dy > 40 && p.dy / (Date.now() - p.at) > 0.5;
        if (name === 'touchcancel' || !(fast || p.dy > 110)) { rest(); return; }
        page.style.transition = still ? '' : 'transform .18s ease-in';
        page.style.transform = 'translateY(100%)';
        setTimeout(function () { shut.click(); setTimeout(rest, 4000); }, still ? 0 : 160);
      });
    });
    on(window, 'pageshow', function (e) { if (e.persisted) rest(); });
  }
};
(function () {
  var page = document.querySelector('.pf-chat-page');
  if (page) window.pfPlanChat(page, new AbortController().signal);
})();
