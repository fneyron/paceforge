// PaceForge - HTMX configuration and the helpers every page shares (toast, confirmation)
(function () {
    var toastTimer = null;
    // One toast for the whole app: the page's own #pf-toast when it has one, else one added to the body.
    function pfToast(message) {
        var el = document.getElementById("pf-toast"), created = false;
        if (!el) {
            el = document.createElement("div");
            el.id = "pf-toast";
            el.className = "pf-toast hidden";
            el.setAttribute("role", "status");
            el.setAttribute("aria-live", "polite");
            document.body.appendChild(el);
            created = true;
        }
        function show() {
            el.textContent = message;
            el.classList.remove("hidden");
            // a toast inside a panel that is hidden (the plan behind the débrief) moves to the body
            if (!el.getClientRects().length && el.parentNode !== document.body) document.body.appendChild(el);
        }
        // a live region announces changes, not its first content: a new one is filled on the next tick
        if (created) setTimeout(show, 0); else show();
        if (toastTimer) clearTimeout(toastTimer);
        toastTimer = setTimeout(function () { el.classList.add("hidden"); }, 2600);
    }
    // A confirmation before something irreversible: pfConfirm(message, onConfirm, confirmLabel).
    // The native dialog has one OK button, so the label is accepted but not shown.
    function pfConfirm(message, onConfirm, confirmLabel) {
        var ok = window.confirm(message);
        if (ok && typeof onConfirm === "function") onConfirm();
        return ok;
    }
    window.pfToast = pfToast;
    window.pfConfirm = pfConfirm;

    // The iPhone app's local reminders (owner, 2026-12-20): the week's sessions handed to the native app, which
    // schedules « Séance du jour » in the morning and « C'était comment ? » in the evening (mobile/src/reminders.ts).
    // Inside the app only, on an athlete's page, at most every 20 min; nothing about health is read or sent.
    (function () {
        if (!window.ReactNativeWebView) return;
        var KEY = "pf-reminders-at";
        if (!/^\/(sante|coaching|activities|activity|simulator|settings)(\/|$)/.test(location.pathname)) {
            // the sign-in page, the landing after a sign-out: the next account's first page hands everything over at once
            try { localStorage.removeItem(KEY); } catch (_) {}
            return;
        }
        function send(force) {
            var now = Date.now();
            try { if (!force && now - Number(localStorage.getItem(KEY) || 0) < 20 * 60 * 1000) return; } catch (_) {}
            fetch("/coaching/rappels", { credentials: "same-origin", headers: { Accept: "application/json" } })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (body) {
                    if (!body || body.v !== 1 || !Array.isArray(body.sessions)) return;
                    try { localStorage.setItem(KEY, String(now)); } catch (_) {}
                    window.ReactNativeWebView.postMessage(JSON.stringify({ type: "coaching-reminders", v: 1, sessions: body.sessions, at: body.at || null, widget: body.widget || null }));
                })
                .catch(function () {});
        }
        send(false);
        document.addEventListener("pf:tabchange", function () { send(false); });
        // « C'était comment ? » by push as soon as a run is detected (owner, 2026-12-20; services/push_ressenti): the
        // native app hands its push token here, after each message above, and it is sent every time: only the server
        // knows whether it still holds it (a sign-out, another account on this phone or Expo made it forget; kept back
        // until the next day, it left a phone signed in again without « C'était comment ? », owner, 25 Dec 2026). The
        // pf_push cookie: a sign-out on this phone forgets it on the server
        // A third argument « matin » (owner, 2026-12-21; services/push_matin): this build takes « Séance du jour » by
        // push too, as the plan reads it that morning, and no longer schedules it on the phone
        // A fourth, « appel » (owner, 2026-12-26: « ça n'a même pas sonnée »): this build holds the coach's ringtone
        window.paceforgePush = function (token, platform, morning, ring) {
            if (typeof token !== "string" || !/^Expo(nent)?PushToken\[[A-Za-z0-9_-]{10,120}\]$/.test(token)) return;
            fetch("/coaching/push", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ token: token, platform: platform === "android" ? "android" : "ios", morning: morning === "matin", ring: ring === "appel" }) })
                .then(function (r) {
                    if (!r.ok) return;
                    document.cookie = "pf_push=" + encodeURIComponent(token) + "; path=/; max-age=31536000; SameSite=Lax; Secure";
                })
                .catch(function () {});
        };
        // a change in Coaching (a ressenti given, a session moved, done or lightened): the reminders follow at once
        document.addEventListener("htmx:afterRequest", function (e) {
            var cfg = e.detail && e.detail.requestConfig;
            if (cfg && String(cfg.verb).toLowerCase() !== "get" && /^\/coaching/.test(String(cfg.path))) send(true);
        });
    })();

    // The last way in was a pointer (a tap, a click), not Tab: data-pf-pointer on <html>, for the few fields whose
    // focus ring a tap must not draw (a text field matches :focus-visible on a tap too: the objective's big hours
    // and minutes, interface.css). Only Tab clears it: typing in the field keeps it.
    document.addEventListener("pointerdown", function () { document.documentElement.setAttribute("data-pf-pointer", ""); }, true);
    document.addEventListener("keydown", function (event) {
        if (event.key === "Tab") document.documentElement.removeAttribute("data-pf-pointer");
    }, true);

    // The ressenti tapped (Coaching, a run's page) is shown as chosen at once; the server's answer then replaces its part.
    document.addEventListener("click", function (event) {
        var feel = event.target.closest && event.target.closest("[data-feel]");
        if (feel) feel.parentNode.querySelectorAll("[data-feel]").forEach(function (b) { b.setAttribute("aria-pressed", String(b === feel)); });
    });

    // Activités › « Semaines précédentes » (partials/load_more.html): aria-disabled while it loads (never disabled:
    // the focus would drop to the page); once the weeks are in, the focus goes to the first one added (its heading)
    // and the polite region under the list says how many came. The button itself is swapped out of band.
    var weeksBefore = null;
    document.addEventListener("htmx:beforeRequest", function (event) {
        var button = event.detail && event.detail.elt;
        if (!button || !button.matches || !button.matches("[data-load-more]")) return;
        var list = document.getElementById("activity-list");
        weeksBefore = list ? list.children.length : null;
        button.setAttribute("aria-disabled", "true");
    });
    document.addEventListener("htmx:afterRequest", function (event) {
        var button = event.detail && event.detail.elt;
        if (button && button.matches && button.matches("[data-load-more]") && button.isConnected) button.removeAttribute("aria-disabled");
    });
    document.addEventListener("htmx:afterSettle", function (event) {
        var list = event.detail && event.detail.target;
        if (!list || list.id !== "activity-list" || weeksBefore === null) return;
        var added = Array.prototype.slice.call(list.children, weeksBefore).filter(function (el) { return el.matches("section[id^='week-']"); });
        weeksBefore = null;
        var heading = added.length ? added[0].querySelector("h2") : null;
        var next = document.querySelector("#load-more [data-load-more]");
        if (heading) heading.focus({ preventScroll: false });
        else if (next) next.focus();
        var live = document.getElementById("load-more-live");
        if (live) live.textContent = added.length ? added.length + (added.length > 1 ? " semaines ajoutées" : " semaine ajoutée") : "Aucune semaine de plus";
    });
})();

document.addEventListener("DOMContentLoaded", function () {
    // Initialize Lucide icons
    if (typeof lucide !== "undefined") {
        lucide.createIcons();
    }

    // Configure HTMX
    document.body.addEventListener("htmx:configRequest", function (event) {
        // Add CSRF token if needed in the future
    });

    // A request that failed or never answered: the detail in the console, one line for the person.
    // Not for a poll (hx-trigger="every …"), nor for the 404 the app answers to stop one, and not
    // again within 10 s: a server that is down must not blink the toast every 3 s.
    var FAILED = "Impossible de charger. Réessaie.", lastFailedToast = 0;
    function requestFailed(event) {
        console.error("HTMX request error:", event.detail);
        var elt = event.detail.elt, xhr = event.detail.xhr;
        if (elt && elt.getAttribute && /\bevery\b/.test(elt.getAttribute("hx-trigger") || "")) return;
        if (xhr && xhr.status === 404) return;
        if (Date.now() - lastFailedToast < 10000) return;
        lastFailedToast = Date.now();
        window.pfToast(FAILED);
    }
    document.body.addEventListener("htmx:responseError", requestFailed);
    document.body.addEventListener("htmx:sendError", requestFailed);

    // Stop polling when an element is removed or swapped out
    document.body.addEventListener("htmx:beforeSwap", function (event) {
        if (event.detail.xhr.status === 404) {
            event.detail.shouldSwap = false;
        } else if (event.detail.xhr.status === 429 || (event.detail.xhr.status === 413
                   && /^text\/html/.test(event.detail.xhr.getResponseHeader("Content-Type") || ""))) {
            // too many of a request for now, or a GPX too heavy: the answer says so, in the form's own error box
            event.detail.shouldSwap = true;
            event.detail.isError = false;
        }
    });

    // Re-initialize Lucide icons after every HTMX content swap
    document.body.addEventListener("htmx:afterSettle", function () {
        if (typeof lucide !== "undefined") {
            lucide.createIcons();
        }
    });

    // Mobile nav toggle
    const navToggle = document.getElementById("nav-toggle");
    const navMenu = document.getElementById("nav-menu");
    if (navToggle && navMenu) {
        navToggle.addEventListener("click", function () {
            navMenu.classList.toggle("hidden");
        });
    }
});
