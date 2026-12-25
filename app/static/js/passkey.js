/* Passkeys: sign in with the face, the finger or the device's code (docs/connexion-sans-mot-de-passe.md).
   Three places: the sign-in page (its button, and the keyboard's own offer on the address), Réglages, and the phone
   app's sign-in sheet (/mobile/signin/…). In the app's own page a passkey cannot be used: its button asks the server
   for a link, which the app opens in the system's sheet (mobile/src/navigation.ts, signInSheetUrl). */
(function () {
  'use strict';
  var agent = navigator.userAgent, native = !!window.ReactNativeWebView;
  // in the app, always: one too old for the sheet hides it all (interface.css, .pf-native-signin). Its flag is not read
  // here: on Android it can come after this script
  var able = native || !!(window.PublicKeyCredential && navigator.credentials && window.isSecureContext);
  var word = /iPhone|iPad/.test(agent) ? 'Face ID ou Touch ID' : /Macintosh/.test(agent) ? 'Touch ID' :
    /Android/.test(agent) ? 'ton empreinte' : /Windows/.test(agent) ? 'Windows Hello' : '';
  var LOST = 'Connexion au serveur impossible. Réessaie.';
  var waiting = null;   // the keyboard's offer: one request at a time in a page, the button's takes its place

  function bytes(text) {
    var raw = atob(text.replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(raw, function (c) { return c.charCodeAt(0); });
  }
  function text(buffer) {
    if (!buffer) return undefined;
    return btoa(String.fromCharCode.apply(null, new Uint8Array(buffer))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  async function post(url, body) {
    var answer;
    try {
      answer = await fetch(url, { method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(body || {}) });
      var data = await answer.json();
      if (answer.ok) return data;
      throw Object.assign(new Error(data.error || LOST), { said: true, unknown: data.unknown });
    } catch (e) { throw e.said ? e : Object.assign(new Error(LOST), { said: true }); }
  }
  async function login(next, app, quiet) {
    var asked = await post('/auth/passkey/options'), options = asked.options;
    options.challenge = bytes(options.challenge); delete options.allowCredentials;
    if (waiting) waiting.abort();
    var control = waiting = new AbortController();
    var found = await navigator.credentials.get({ publicKey: options, signal: control.signal, mediation: quiet ? 'conditional' : undefined });
    if (waiting === control) waiting = null;
    var r = found.response;
    try {
      return (await post('/auth/passkey/login', { state: asked.state, next: next || '', app: app || '',
        credential: { id: found.id, rawId: text(found.rawId), type: found.type, response: { clientDataJSON: text(r.clientDataJSON),
          authenticatorData: text(r.authenticatorData), signature: text(r.signature), userHandle: text(r.userHandle) } } })).next;
    } catch (e) {
      // removed in Réglages: the device stops offering it
      if (e.unknown && window.PublicKeyCredential.signalUnknownCredential) {
        window.PublicKeyCredential.signalUnknownCredential({ rpId: options.rpId, credentialId: found.id }).catch(function () {});
      }
      throw e;
    }
  }
  async function add() {
    var asked = await post('/settings/passkeys/options'), options = asked.options;
    options.challenge = bytes(options.challenge); options.user.id = bytes(options.user.id);
    (options.excludeCredentials || []).forEach(function (c) { c.id = bytes(c.id); });
    var made = await navigator.credentials.create({ publicKey: options }), r = made.response;
    await post('/settings/passkeys', { state: asked.state, credential: { id: made.id, rawId: text(made.rawId), type: made.type,
      response: { clientDataJSON: text(r.clientDataJSON), attestationObject: text(r.attestationObject),
        transports: r.getTransports ? r.getTransports() : undefined } } });
  }
  function say(el, message) { if (el) { el.textContent = message; el.hidden = !message; } }
  function words(root) { if (word) root.querySelectorAll('[data-passkey-word]').forEach(function (el) { el.textContent = word; }); }
  // the device's own refusal: closed by hand, no passkey here, or already one on this device
  function reason(e, none) { return e.said ? e.message : e.name === 'InvalidStateError' ? 'Déjà activé sur cet appareil.' : none; }

  function signInPage(box) {
    var button = box.querySelector('button'), error = box.querySelector('[data-passkey-error]'), next = box.dataset.next;
    if (word) box.querySelector('[data-passkey-label]').textContent = 'Continuer avec ' + word;
    box.hidden = false;
    button.addEventListener('click', async function () {
      button.disabled = true; say(error, '');
      try { location.href = native ? (await post('/auth/app/begin/passkey')).link : await login(next); }
      catch (e) { say(error, reason(e, 'Pas encore activé\u202f? Connecte-toi avec ton mot de passe, puis va dans Réglages\u00a0› Sans mot de passe.')); }
      finally { button.disabled = false; }
    });
    // the address field's own offer, where the browser has one: nothing to touch but the keyboard's suggestion
    if (native || !window.PublicKeyCredential.isConditionalMediationAvailable) return;
    window.PublicKeyCredential.isConditionalMediationAvailable().then(async function (yes) {
      if (!yes) return;
      try { location.href = await login(next, '', true); }
      catch (e) { if (e.said && e.message !== LOST) say(error, e.message); }
    });
  }
  function settingsRow(row) {
    row.hidden = false; words(row);
    var box = row.querySelector('[data-passkey-add]'), button = box.querySelector('button'), error = row.querySelector('[data-passkey-error]');
    box.hidden = false;
    button.addEventListener('click', async function () {
      button.disabled = true; say(error, '');
      try {
        if (native) location.href = (await post('/settings/passkeys/app')).link;
        else {
          await add();
          if (!row.isConnected) return;
          if (window.paceforgeTabs && window.paceforgeTabs.reload) window.paceforgeTabs.reload(); else location.reload();
        }
      } catch (e) { say(error, reason(e, 'Pas activé. Réessaie quand tu veux.')); }
      finally { button.disabled = false; }
    });
  }
  function sheet(button) {
    var adding = button.dataset.passkeySheet === 'add', error = document.getElementById('pk-error');
    var link = location.hash.slice(1);
    words(document);
    async function go() {
      button.disabled = true; say(error, '');
      try { if (adding) { await add(); location.href = button.dataset.done; } else location.href = await login('', link); }
      catch (e) { say(error, reason(e, adding ? 'Pas activé. Réessaie, ou annule.' : 'Pas de clé d’accès utilisée. Réessaie, ou annule et prends ton mot de passe.')); }
      finally { button.disabled = false; }
    }
    if (!adding) {
      history.replaceState(null, '', location.pathname);
      if (!link) { location.replace(button.dataset.expired); return; }
    }
    button.addEventListener('click', go);
    if (!adding) go();   // asked already in the app: the face at once; the button stays for a second try
  }
  // Google and Apple: links in a browser; in the app, whose page they refuse, the same system sheet
  if (native && able) document.querySelectorAll('[data-identity]').forEach(function (a) {
    a.addEventListener('click', async function (event) {
      event.preventDefault();
      try { location.href = (await post('/auth/app/begin/' + a.dataset.identity)).link; } catch (e) { if (window.pfToast) window.pfToast(e.message); }
    });
  });
  if (!able) {
    if (document.querySelector('[data-passkey-sheet]')) say(document.getElementById('pk-error'), 'Ce navigateur ne sait pas utiliser une clé d’accès.');
    return;
  }
  document.querySelectorAll('[data-passkey-login]').forEach(signInPage);
  document.querySelectorAll('[data-passkey-settings]').forEach(settingsRow);
  document.querySelectorAll('[data-passkey-sheet]').forEach(sheet);
})();
