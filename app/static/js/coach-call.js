/* The coach's call over Coaching (owner, 26 Dec 2026: « déclenche peut être même un appel comme Duolingo », « Comment
   fait Duolingo ? Tu calque sur lui »; services/coach_call.py, partials/coach_call.html).
   - /coaching?appel=1 (the notification « Ton coach t'appelle ») : the screen rings until one picks up or refuses.
   - Picked up: the coach speaks first (a recorded line; its words are written under it, for a phone on silent), then
     one answers with a button, the coach answers back and hangs up himself.
   - Then the screen does what was answered: the session opens, or the chat.
   - For the accounts the coach really talks with (data-voice; owner, 26 Dec 2026: « Et je n'ai pas pu discuter avec
     lui »): picking up opens a live conversation instead (ElevenLabs' client, static/js/vendor/elevenlabs, loaded
     only then), the microphone asked for at that moment. It ends by itself after the seconds the server gave, or
     when either hangs up. Whatever fails (microphone refused, the day's calls spent, no network): the recorded call.
   The page under it stays loaded. A page left takes the call with it. */
(function () {
  'use strict';
  var params = new URLSearchParams(location.search);
  if (!params.has('appel')) return;
  params.delete('appel');
  var rest = params.toString();
  history.replaceState(history.state, '', location.pathname + (rest ? '?' + rest : '') + location.hash);

  var root = null, sound = null, ring = null, clock = null, gone = false, live = null, liveEnd = null;
  var VENDOR = '/static/js/vendor/elevenlabs/';
  var still = matchMedia('(prefers-reduced-motion: reduce)').matches;

  // the ring: two short tones, as a phone's, made here (no file); a browser that wants a touch first stays silent
  function ringing() {
    var Ctx = window.AudioContext || window.webkitAudioContext, ctx = null;
    function tone() {
      try {
        ctx = ctx || new Ctx();
        [0, 0.36].forEach(function (at) {
          var osc = ctx.createOscillator(), gain = ctx.createGain(), t = ctx.currentTime + at;
          osc.type = 'sine'; osc.frequency.value = 440; osc.connect(gain); gain.connect(ctx.destination);
          gain.gain.setValueAtTime(0, t); gain.gain.linearRampToValueAtTime(0.16, t + 0.03);
          gain.gain.setValueAtTime(0.16, t + 0.24); gain.gain.linearRampToValueAtTime(0, t + 0.3);
          osc.start(t); osc.stop(t + 0.32);
        });
      } catch (_) {}
      try { if (navigator.vibrate) navigator.vibrate([240, 120, 240]); } catch (_) {}
    }
    if (Ctx) tone();
    var timer = setInterval(function () { if (Ctx) tone(); }, 2400);
    return function () {
      clearInterval(timer);
      try { if (navigator.vibrate) navigator.vibrate(0); } catch (_) {}
      try { if (ctx) ctx.close(); } catch (_) {}
    };
  }

  function quiet() { if (sound) { sound.pause(); sound = null; } }
  function hush() {
    clearTimeout(liveEnd);
    var was = live; live = null;
    if (was) { try { was.endSession(); } catch (_) {} }
  }

  function script(src) {
    return new Promise(function (resolve, reject) {
      if (window.ElevenLabsClient) return resolve();
      var tag = document.createElement('script');
      tag.src = src; tag.onload = resolve; tag.onerror = reject;
      document.head.appendChild(tag);
    });
  }

  // the live conversation; rejects when it cannot begin (then the recorded call takes over)
  function talk() {
    var line = root.querySelector('#coach-call-line'), v = root.dataset.voice;
    return fetch('/coaching/appel/voix', { method: 'POST', credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error('voice ' + r.status); return r.json(); })
      .then(function (start) {
        return script(VENDOR + 'client.js?v=' + v).then(function () {
          return window.ElevenLabsClient.Conversation.startSession({
            agentId: start.agent, connectionType: 'websocket',
            dynamicVariables: { seance: start.seance, etat: start.etat },
            workletPaths: { rawAudioProcessor: VENDOR + 'rawAudioProcessor.js?v=' + v,
                            audioConcatProcessor: VENDOR + 'audioConcatProcessor.js?v=' + v },
            libsampleratePath: VENDOR + 'libsamplerate.worklet.js?v=' + v,
            onMessage: function (m) { if (!gone && m && m.source === 'ai' && m.message) line.textContent = m.message; },
            onModeChange: function (m) { if (!gone) root.classList.toggle('is-speaking', !!m && m.mode === 'speaking'); },
            onDisconnect: function () { if (live) { live = null; hangUp('session'); } },
            onError: function () {}
          });
        }).then(function (conversation) {
          if (gone) { try { conversation.endSession(); } catch (_) {} return; }
          live = conversation;
          root.classList.add('is-live');
          liveEnd = setTimeout(function () { hush(); hangUp('session'); }, Math.max(20, start.seconds || 120) * 1000);
        });
      });
  }
  function close() {
    if (gone) return;
    gone = true;
    if (ring) ring();
    quiet();
    hush();
    clearInterval(clock);
    document.removeEventListener('keydown', onKey);
    document.removeEventListener('pf:leave', close);
    document.documentElement.classList.remove('pf-call-open');
    if (root) root.remove();
  }
  function onKey(event) { if (event.key === 'Escape') close(); }

  // the coach says a line: its sound, its words under it; `after` once he is done (or 1.2 s per 10 words, silent)
  function say(src, words, after) {
    var line = root.querySelector('#coach-call-line'), done = false;
    function end() { if (done || gone) return; done = true; root.classList.remove('is-speaking'); after(); }
    quiet();
    line.textContent = words;
    root.classList.add('is-speaking');
    var wait = Math.max(2500, words.split(/\s+/).length * 330);
    try {
      sound = new Audio(src);
      sound.addEventListener('ended', end);
      sound.addEventListener('error', function () { setTimeout(end, wait); });
      var played = sound.play();
      if (played && played.catch) played.catch(function () { setTimeout(end, wait); });
    } catch (_) { setTimeout(end, wait); }
    setTimeout(end, wait + 9000); // whatever the sound does
  }

  function hangUp(then) {
    if (gone) return;
    root.classList.remove('is-talking'); root.classList.add('is-ended');
    clearInterval(clock);
    setTimeout(function () {
      var sid = root.dataset.sid;
      close();
      if (then === 'chat') { var chat = document.getElementById('chat-button'); if (chat && !chat.hidden) chat.click(); }
      else if (then === 'session' && sid) {
        var item = document.querySelector('.pf-cal-week-view [data-open="s' + sid + '"], [data-open="s' + sid + '"]');
        if (item) item.click();
      }
    }, still ? 300 : 900);
  }

  function pickUp(button) {
    if (ring) { ring(); ring = null; }
    root.classList.remove('is-ringing'); root.classList.add('is-talking');
    var began = Date.now(), time = root.querySelector('#coach-call-time');
    clock = setInterval(function () {
      var s = Math.floor((Date.now() - began) / 1000);
      time.textContent = Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
    }, 500);
    var answers = root.querySelector('#coach-call-answers');
    function recorded() {
      if (gone) return;
      say(button.dataset.sound, root.querySelector('#coach-call-line').dataset.first, function () {
        if (answers.children.length) root.classList.add('is-asking');
        else hangUp(null); // nothing to answer (a rest day): the coach hangs up
      });
    }
    if (root.dataset.voice) talk().catch(recorded);
    else recorded();
  }

  function open(html) {
    if (gone || !document.querySelector('.pf-coach')) return;
    var box = document.createElement('div');
    box.innerHTML = html;
    root = box.querySelector('#coach-call');
    if (!root) return;
    document.body.appendChild(root);
    document.documentElement.classList.add('pf-call-open');
    ring = ringing();
    document.addEventListener('keydown', onKey);
    document.addEventListener('pf:leave', close);
    root.addEventListener('click', function (event) {
      var button = event.target.closest('button');
      if (!button) return;
      if (button.hasAttribute('data-pickup')) pickUp(button);
      else if (button.hasAttribute('data-hangup')) close();
      else if (button.dataset.answer) {
        root.classList.remove('is-asking');
        say(button.dataset.sound, button.dataset.back, function () { hangUp(button.dataset.then); });
      }
    });
  }

  fetch('/coaching/appel', { headers: { Accept: 'text/html' }, credentials: 'same-origin' })
    .then(function (r) { return r.status === 200 ? r.text() : ''; })
    .then(function (html) { if (html) open(html); })
    .catch(function () {});
})();
