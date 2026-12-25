/* What goes wrong on the page is told by itself (docs/problemes.md; owner, 25 Dec 2026: « Il faut remonter
   automatiquement les erreurs »): a script that fails, a file that does not load, the app's account check left without an
   answer, a brand's « Connecter » touched. Loaded first on every page, so that installed apps report too.
   No health data: the server keeps neither figures nor quoted text (services/problems.clean_message). */
(function () {
  'use strict';
  if (window.paceforgeProblem) return;
  var URL_ = '/api/problems', MAX = 10, sent = {}, count = 0, leaving = false;
  var plain = window.fetch && window.fetch.bind(window);
  function post(body) {
    if (!plain) return;
    try {
      plain(URL_, { method: 'POST', credentials: 'same-origin', keepalive: true, headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) }).catch(function () {});
    } catch (_) { /* a report never fails the page */ }
  }
  // { kind, message, stack, brand, screen }: the same one once a page, MAX of them at most
  function tell(problem) {
    var key = [problem.kind, problem.message, problem.brand].join('|');
    if (sent[key] || count >= MAX || navigator.onLine === false) return;
    sent[key] = true; count++;
    post({ kind: problem.kind, message: String(problem.message || '').slice(0, 2000), stack: String(problem.stack || '').slice(0, 6000),
      brand: problem.brand || '', screen: problem.screen || location.pathname });
  }
  window.paceforgeProblem = tell;
  window.addEventListener('pagehide', function () { leaving = true; });
  window.addEventListener('pageshow', function () { leaving = false; });

  // not ours, or not a failure: another site's or an extension's script, a request cut by leaving the page, no network
  var NOISE = /^Script error\.?$|ResizeObserver loop|AbortError|aborted|Failed to fetch|Load failed|NetworkError|network connection|NotAllowedError|The play\(\) request/i;
  function script(message, stack, file) {
    if (leaving || NOISE.test(message) || (file && file.indexOf(location.origin) !== 0) ||
        /(chrome|moz|safari(-web)?)-extension:/.test(stack || '')) return;
    tell({ kind: 'script', message: message, stack: stack });
  }
  window.addEventListener('error', function (event) {
    var el = event.target;
    if (el && el !== window && el.tagName) {
      var file = el.tagName === 'SCRIPT' ? el.src : el.tagName === 'LINK' && /stylesheet/.test(el.rel) ? el.href : '';
      if (file && file.indexOf(location.origin) === 0 && !leaving) {
        tell({ kind: 'reseau', message: 'Fichier non chargé ' + file.split('?')[0].split('/').pop().replace(/[\d.]+/g, '.') });
      }
      return;
    }
    if (event.message) script(String(event.message), (event.error && event.error.stack) || (event.filename + ':' + event.lineno + ':' + event.colno), event.filename);
  }, true);
  window.addEventListener('unhandledrejection', function (event) {
    var why = event.reason;
    if (why instanceof Error) script(why.name + ': ' + why.message, why.stack);
  });

  // The requests of the page. The server keeps its own 500s; a 502 to 504 is a deploy or an outage; a refusal (403, 405,
  // 413) is a page and a server that disagree. The app's account check (mobile/src/bridge.ts) is told whatever stops it:
  // the app then says « La connexion au compte prend trop de temps » and nobody else knew (Adrien, 25 Dec 2026).
  var CHECK = /^\/mobile\/(session|connections)$/;
  if (plain) window.fetch = function (input, options) {
    var path = '', began = Date.now(), asked;
    try { asked = new URL(typeof input === 'string' ? input : input.url || String(input), location.href); path = asked.origin === location.origin ? asked.pathname : ''; } catch (_) { /* the browser says it */ }
    var brand = path && CHECK.test(path) ? asked.searchParams.get('provider') || '' : '';
    var answer = plain(input, options);
    if (!path || path === URL_) return answer;
    answer.then(function (response) {
      if (response.status >= 502 && response.status <= 504) tell({ kind: 'reseau', message: 'Serveur injoignable (' + response.status + ')', screen: path });
      else if ([403, 405, 413].indexOf(response.status) >= 0) tell({ kind: CHECK.test(path) ? 'ecran' : 'refus', message: 'Demande refusée (' + response.status + ')', screen: path, brand: brand });
      else if (CHECK.test(path) && !response.ok && response.status !== 401 && response.status < 500) tell({ kind: 'ecran', message: 'Vérification du compte refusée (' + response.status + ')', screen: path, brand: brand });
    }, function () {
      // cut after its whole delay: no answer came (cut earlier: the page was left)
      if (CHECK.test(path) && !leaving && !document.hidden && Date.now() - began >= 24000) {
        tell({ kind: 'ecran', message: 'La vérification du compte n’a pas eu de réponse', screen: path, brand: brand });
      }
    });
    return answer;
  };

  // A brand's « Connecter »: the first step of its connection, followed by the server until its return.
  var CONNECT = /^\/(?:connect\/(\w+)|(coros)\/connect|auth\/(strava))$/;
  document.addEventListener('click', function (event) {
    var link = event.target.closest && event.target.closest('a[href]');
    if (!link) return;
    if (link.dataset.connectCancel) { post({ kind: 'annule', brand: link.dataset.connectCancel }); return; }
    var found = link.origin === location.origin && CONNECT.exec(link.pathname);
    if (found) post({ kind: 'touche', brand: found[1] || found[2] || found[3] });
  }, true);
})();
