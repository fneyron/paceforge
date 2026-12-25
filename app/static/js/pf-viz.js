/* PaceForge — pf-viz.js: the one interaction layer for every server-drawn chart.
   The server (app/services/viz.py + partials/_viz.html) draws every mark and prints every string in
   French; this file only moves the selection: crosshair, readout text, the selected mark, the
   accessible state. No colour and no number formatting here (interface.css styles the classes on
   --pf-* tokens, so the theme toggle needs no redraw), no dependency.
   Contract, inside <figure class="pf-viz" data-viz [data-viz-group="…"]>:
     svg.pf-viz-svg ....... fixed viewBox; optional g.pf-viz-cross (a line + one circle per y series, at x=0;
                            .is-none on it when the selected day has no value in any series)
     [data-i="k"] ......... per-mark elements: the selected one gets .is-sel
     [data-r] ............. readout slots, filled in DOM order from D.r[k]
     [data-viz-detail-for]  optional context outside the figure, in Santé's shared explanation disclosure
     [data-step="±1"] ..... the 44×44 ‹ › buttons, when the figure has them (aria-disabled at either end, never
                            disabled: they keep focus); Santé's cards have none: a tap selects, a drag scrubs
     data-tone ............ on the figure, D.t[k] (the selected point's tone: its readout's word wears it, by CSS)
     [data-r-href] ........ a link following D.h[k]: its row is always there (visibility only, so the plot never
                            moves under the finger); hidden, aria-hidden and out of the tab order when null
     input.pf-viz-range ... visually hidden native range: arrows ±1, PageUp/PageDown ±7, Home/End, Esc back
                            to the default; aria-valuetext = D.a[k]
     [data-live] .......... polite live region: speaks once after a pointer scrub or a step, only in the
                            figure being touched
     script.pf-viz-data ... {x, y, d (ISO dates), r, a, h, sel, link, rest?, restA?, back?, t?, e?, rows?}
                            e: each mark's left edge, for marks of unequal widths (an activity's laps): the
                            pointer selects the mark it is over, not the nearest centre; rows: a selector outside
                            the figure whose [data-i] children are marked with the selection (the laps' table)
   Figures of one data-viz-group follow each other by date (silently); a figure without that date shows « — ».
   The readout's height is reserved for its tallest line (measured once the figure is laid out, again when
   its width changes), so selecting never moves the plot. A touch selects on a tap or a horizontal drag only:
   a vertical swipe scrolls the page and leaves the selection as it was; a second tap on the selected day goes
   back to the resting readout. A mouse reads by hovering, like a tooltip: leaving the figure goes back to the
   default (the resting readout), so no hovered value stays printed twice.
   Range toggles: [data-viz-ranges] [data-range] show the matching [data-range-panel] in the closest
   [data-viz-scope] and write ?r= (or the toggle's data-viz-param: history.replaceState), also into the links
   marked data-viz-carry="<param>"; a toggle that is a GET form works without JS too (its submit is the
   fallback, prevented here). Lazy panels (hx-get, hx-trigger="click once") are picked up on
   htmx:afterSettle. */
(function () {
  "use strict";
  var motion = !(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);

  function nearest(xs, x) {
    var lo = 0, hi = xs.length - 1;
    if (hi <= 0) return 0;
    while (hi - lo > 1) { var m = (lo + hi) >> 1; if (xs[m] <= x) lo = m; else hi = m; }
    return (x - xs[lo] <= xs[hi] - x) ? lo : hi;
  }

  function setup(fig) {
    if (fig.__pfviz) return;
    var dataEl = fig.querySelector("script.pf-viz-data"), svg = fig.querySelector("svg.pf-viz-svg");
    if (!dataEl || !svg) return;
    var D;
    try { D = JSON.parse(dataEl.textContent); } catch (e) { return; }
    if (!D.x || !D.x.length) return;
    fig.__pfviz = true;
    var input = fig.querySelector("input.pf-viz-range"), live = fig.querySelector("[data-live]"),
        cross = svg.querySelector(".pf-viz-cross"), dots = cross ? cross.querySelectorAll("circle") : [],
        slots = fig.querySelectorAll("[data-r]"), marks = svg.querySelectorAll("[data-i]"),
        steps = fig.querySelectorAll("[data-step]"), hrefEl = fig.querySelector("[data-r-href]"),
        group = fig.getAttribute("data-viz-group"), dflt = D.sel == null ? D.x.length - 1 : D.sel,
        cur = -1, pending = null, liveT = null, drag = false, touch = null,
        readBox = fig.querySelector(".pf-viz-read"),
        // D.rest: a resting readout (« semaine type : 7h40 ») shown until a touch; it sits one step
        // after the last point (index D.x.length): › from the last point and Esc come back to it
        rest = D.rest || null, END = D.x.length, top = END - 1 + (rest ? 1 : 0),
        // D.back: where ‹ (or ←) from the resting readout lands, the latest point already lived (not a future slot)
        back = rest && D.back != null ? D.back : END - 1;
    if (rest) dflt = END;
    var byI = {}, rowBox = D.rows ? document.querySelector(D.rows) : null;
    if (rowBox) marks = Array.prototype.slice.call(marks).concat(Array.prototype.slice.call(rowBox.querySelectorAll("[data-i]")));
    for (var m = 0; m < marks.length; m++) {
      var k = marks[m].getAttribute("data-i");
      (byI[k] = byI[k] || []).push(marks[m]);
    }

    function mark(i, on) {
      var ms = byI[i] || [];
      for (var j = 0; j < ms.length; j++) ms[j].classList.toggle("is-sel", on);
    }

    function tone(i) {   // a class-like attribute, never a colour: CSS colours the readout's word
      if (D.t) fig.setAttribute("data-tone", (i >= 0 && i < D.t.length && D.t[i]) || "");
    }

    function nights(i) {
      var panel = D.link ? document.querySelector(D.link) : null;
      if (!panel) return;
      var shown = false, ns = panel.querySelectorAll("[data-night]");
      for (var n = 0; n < ns.length; n++) {
        var key = ns[n].getAttribute("data-night");
        if (key === "none") continue;
        var on = key === String(i);
        ns[n].toggleAttribute("hidden", !on);   // SVG elements have no .hidden property
        shown = shown || on;
      }
      var none = panel.querySelector('[data-night="none"]');
      if (none) none.toggleAttribute("hidden", shown);
    }

    function stepState() {   // aria-disabled, never disabled: a focused button that disables itself drops focus
      for (var s = 0; s < steps.length; s++) {
        var dir = +steps[s].getAttribute("data-step");
        var off = cur < 0 ? false : (dir < 0 ? cur <= 0 : cur >= top);
        steps[s].setAttribute("aria-disabled", off ? "true" : "false");
      }
    }

    function link(h) {   // the row stays; only its content shows or not
      if (!hrefEl) return;
      hrefEl.classList.toggle("is-off", !h);
      if (h) {
        hrefEl.href = h.href || h; hrefEl.textContent = h.label || "Voir";
        hrefEl.removeAttribute("aria-hidden"); hrefEl.removeAttribute("tabindex");
      } else {
        hrefEl.setAttribute("aria-hidden", "true"); hrefEl.setAttribute("tabindex", "-1");
      }
    }

    // Santé keeps sources and reference details in one shared disclosure. Its
    // selected-point context follows the graph without putting brands back in
    // the visible date. Re-query so a refreshed disclosure cannot keep old nodes.
    function detail(text) {
      var targets = document.querySelectorAll("[data-viz-detail-for]");
      var key = fig.getAttribute("data-viz-key");
      for (var j = 0; j < targets.length; j++) {
        if (targets[j].getAttribute("data-viz-detail-for") === key) targets[j].textContent = text || "";
      }
    }

    // the readouts of the other panels of this figure's range toggle (Activités: Durée · Distance · D+): measured
    // with its own, so that switching the measure never moves the plot either (« +2 140 m » wraps where « 5h40 »
    // does not)
    function siblings() {
      var scope = fig.closest("[data-range-panel]") && fig.closest("[data-viz-scope]"), out = [];
      if (!scope) return out;
      scope.querySelectorAll("[data-range-panel] figure[data-viz] script.pf-viz-data").forEach(function (el) {
        if (el === dataEl) return;
        try {
          var o = JSON.parse(el.textContent);
          out = out.concat(o.r || []);
          if (o.rest) out.push(o.rest);
        } catch (_) { /* a panel without readouts adds nothing */ }
      });
      return out;
    }

    // the readout's tallest line, so that no selection moves the plot: the longest readouts are measured
    // (a dozen at most), with the resting one and « — »; again when the figure's width changes
    var lastW = -1, lastFont = "";
    function reserve() {
      // These cards already have a fixed one-line readout and an overlay date.
      // Measuring every candidate here forces repeated synchronous layouts.
      if (fig.classList.contains("pf-viz-quiet")) return;
      if (!readBox || !slots.length) return;
      var w = readBox.clientWidth;
      if (!w) return;
      var font = getComputedStyle(readBox).fontSize;
      if (w === lastW && font === lastFont) return;
      lastW = w; lastFont = font;
      var rows = (D.r || []).concat(siblings()).map(function (r, i) { return { r: r || [], i: i }; });
      function len(r, k) { return ((r[k] || "") + "").length; }
      var cand = rows.slice().sort(function (a, b) { return (len(b.r, 1) + len(b.r, 2)) - (len(a.r, 1) + len(a.r, 2)); })
        .slice(0, 12).concat(rows.slice().sort(function (a, b) { return len(b.r, 0) - len(a.r, 0); }).slice(0, 4))
        .map(function (o) { return o.r; });
      if (rest) cand.push(rest);
      cand.push(["", "—", ""]);
      // Measure copies together. Updating the visible readout and reading its
      // height for each candidate forces a complete page layout every time.
      // These copies inherit the figure's fonts and width, but never participate
      // in its flow, accessibility tree, focus order or chart interactions.
      var rail = document.createElement("div"), copies = [];
      rail.setAttribute("aria-hidden", "true"); rail.setAttribute("inert", "");
      rail.style.cssText = "position:absolute;visibility:hidden;pointer-events:none;contain:layout style;left:0;top:0;width:" + w + "px";
      for (var c = 0; c < cand.length; c++) {
        var copy = readBox.cloneNode(true), texts = copy.querySelectorAll("[data-r]");
        copy.style.minHeight = "";
        for (var k = 0; k < texts.length; k++) texts[k].textContent = cand[c][k] || "";
        rail.appendChild(copy); copies.push(copy);
      }
      fig.appendChild(rail);
      var max = 0;
      for (var n = 0; n < copies.length; n++) max = Math.max(max, copies[n].offsetHeight);
      rail.remove();
      if (max) readBox.style.minHeight = max + "px";
    }

    // opts.silent: following another figure of the group (no event, no speech)
    function select(i, opts) {
      opts = opts || {};
      var quiet = fig.classList.contains("pf-viz-quiet");
      i = Math.max(0, Math.min(top, i | 0));
      // The visible dated readout and an explicit historical selection are
      // distinct: page-state must never pin an untouched default to yesterday.
      // a boolean, always: toggle(…, undefined) flips the class (a silent default select marked a figure inspected)
      fig.classList.toggle("is-inspecting", i !== END && (!opts.silent || !!opts.follow));
      var average = fig.querySelector("[data-average]");
      if (average) average.hidden = i === END;
      if (i === cur) return;
      if (rest && i === END) { resting(); return; }
      mark(cur, false);
      cur = i; pending = null;
      mark(i, true);
      if (cross) {
        cross.style.visibility = "";
        cross.style.transform = "translateX(" + D.x[i] + "px)";
        var none = dots.length > 0;
        for (var s = 0; s < dots.length; s++) {
          var y = D.y && D.y[s] ? D.y[s][i] : null;
          dots[s].style.visibility = y == null ? "hidden" : "";
          if (y != null) { dots[s].setAttribute("cy", y); none = false; }
        }
        // no value that day: a night card's dashed hairline (.pf-viz-at) marks the place instead of the ring
        cross.classList.toggle("is-none", none);
      }
      var r = (D.r && D.r[i]) || [];
      for (var k = 0; k < slots.length; k++) {
        slots[k].textContent = quiet && k === 2 ? ((D.selectionDates || D.dateLabels || [])[i] || "") : r[k] || "";
      }
      detail(r[3]);
      tone(i);
      if (input) { input.value = i; input.setAttribute("aria-valuetext", D.a ? D.a[i] : r.join(" ")); }
      link(D.h && D.h[i]);
      nights(i);
      stepState();
      if (!opts.silent && group && D.d) {
        document.dispatchEvent(new CustomEvent("pfviz:sel", { detail: { group: group, date: D.d[i], src: fig } }));
      }
      told(i);
    }

    // Santé's charts drawn by ECharts (sante-charts.js) follow the selection: the figure says which point it shows
    function told(i) { fig.dispatchEvent(new CustomEvent("pfviz:selected", { detail: { i: i } })); }

    function resting() {   // nothing selected: the server's resting readout
      mark(cur, false);
      cur = END; pending = null;
      if (cross) cross.style.visibility = "hidden";
      for (var k = 0; k < slots.length; k++) slots[k].textContent = rest[k] || "";
      detail(rest[3]);
      if (fig.classList.contains("pf-viz-quiet") && slots[2]) slots[2].textContent = "";
      tone(-1);
      if (input) { input.value = END; input.setAttribute("aria-valuetext", D.restA || rest.join(" ")); }
      link(null);
      nights(-1);
      stepState();
      told(-1);
    }

    function blank(date) {   // this figure has no such day: « — », no mark, no crosshair
      mark(cur, false);
      cur = -1; pending = date;
      if (cross) cross.style.visibility = "hidden";
      for (var k = 0; k < slots.length; k++) slots[k].textContent = k === 1 ? "—" : "";
      detail("");
      tone(-1);
      link(null);
      nights(-1);
      stepState();
      told(-1);
    }

    function announce() {
      if (!live || !D.a || cur < 0) return;
      clearTimeout(liveT);
      liveT = setTimeout(function () { live.textContent = cur === END ? (D.restA || "") : D.a[cur]; }, 350);
    }

    function indexAt(e) {
      var ctm = svg.getScreenCTM();
      if (!ctm) return cur;
      var p = svg.createSVGPoint();
      p.x = e.clientX; p.y = e.clientY;
      var x = p.matrixTransform(ctm.inverse()).x;
      if (D.e) {   // the last mark whose left edge is at or before x (a mark without width shares the next one's)
        var lo = 0, hi = D.e.length - 1;
        while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (D.e[mid] <= x) lo = mid; else hi = mid - 1; }
        return lo;
      }
      return nearest(D.x, x);
    }

    function from(dir) {   // where a step starts after following a date this figure lacks
      if (rest && cur === END && dir < 0) return back;
      if (cur >= 0 || !pending || !D.d) return cur + dir;
      for (var i = 0; i < D.d.length; i++) if (D.d[i] > pending) return dir > 0 ? i : i - 1;
      return dir > 0 ? D.d.length : D.d.length - 1;
    }

    // a tap selects (the single-pointer alternative, WCAG 2.5.7); a horizontal drag scrubs;
    // touch-action: pan-y leaves vertical page scroll to the browser (which then sends pointercancel).
    // A touch selects nothing until it is a tap (lifted within 8 px) or a scrub (8 px sideways first):
    // a swipe that scrolls the page never changes the selection. Mouse and pen select at once.
    var SLOP = 8;
    var point = null, frame = null;
    function flushPoint() {
      frame = null;
      if (point && fig.isConnected) select(indexAt(point));
      point = null;
    }
    function queuePoint(e) {
      point = { clientX: e.clientX, clientY: e.clientY };
      if (frame === null) frame = requestAnimationFrame(flushPoint);
    }
    function cancelPoint() {
      if (frame !== null) cancelAnimationFrame(frame);
      frame = null; point = null;
    }
    svg.addEventListener("pointerdown", function (e) {
      if (e.button > 0) return;
      if (e.pointerType === "touch") { touch = { x: e.clientX, y: e.clientY, scrub: false, vertical: false }; return; }
      drag = true;
      try { svg.setPointerCapture(e.pointerId); } catch (_) {}
      select(indexAt(e));
    }, { passive: true });
    svg.addEventListener("pointermove", function (e) {
      if (touch) {
        if (touch.vertical) return;
        if (!touch.scrub) {
          var dx = Math.abs(e.clientX - touch.x), dy = Math.abs(e.clientY - touch.y);
          if (dy > SLOP && dy >= dx) { touch.vertical = true; return; }
          if (dx <= SLOP || dx <= dy) return;
          touch.scrub = true;
          try { svg.setPointerCapture(e.pointerId); } catch (_) {}
        }
        queuePoint(e);
        return;
      }
      if (drag || e.pointerType === "mouse") queuePoint(e);   // at most one DOM update per frame
    }, { passive: true });
    svg.addEventListener("pointerup", function (e) {
      if (frame !== null) { cancelAnimationFrame(frame); flushPoint(); }
      if (touch) {
        var t = touch;
        touch = null;
        if (!t.vertical && !t.scrub && Math.abs(e.clientX - t.x) <= SLOP && Math.abs(e.clientY - t.y) <= SLOP) {
          var i = indexAt(e);
          select(i === cur && cur !== dflt ? dflt : i);   // the selected day again: back to the rest
        }
        if (!t.vertical) announce();
        return;
      }
      if (drag) { drag = false; announce(); }
    }, { passive: true });
    svg.addEventListener("pointercancel", function () { cancelPoint(); touch = null; drag = false; });
    // a mouse that leaves the figure (not just the plot: its readout's link stays reachable) puts it back to rest
    fig.addEventListener("pointerleave", function (e) {
      if (e.pointerType === "mouse" && !drag) { cancelPoint(); select(dflt, { silent: true }); }
    });

    for (var s = 0; s < steps.length; s++) {
      steps[s].addEventListener("click", function () {
        if (this.getAttribute("aria-disabled") === "true") return;
        var dir = +this.getAttribute("data-step");
        select(from(dir));
        announce();
      });
    }

    if (input) {
      input.min = 0; input.max = top; input.step = 1;
      input.addEventListener("focus", function () {
        if (fig.classList.contains("pf-viz-quiet") && cur >= 0) select(cur);
      });
      input.addEventListener("input", function () {
        var v = +input.value;
        select(rest && cur === END && v === END - 1 ? back : v);
      });
      input.addEventListener("keydown", function (e) {
        if (e.key === "Escape") { e.preventDefault(); select(dflt, { silent: fig.classList.contains("pf-viz-quiet") }); fig.classList.remove("is-inspecting"); }
        else if (e.key === "PageUp" || e.key === "PageDown") {   // a week at a time
          e.preventDefault(); select(Math.max(0, cur) + (e.key === "PageUp" ? 7 : -7));
        }
      });
    }

    var follow;
    if (group) {
      follow = function (e) {
        var g = e.detail || {};
        if (g.src === fig || g.group !== group || !document.body.contains(fig)) return;
        var i = D.d ? D.d.indexOf(g.date) : -1;
        if (i >= 0) select(i, { silent: true, follow: true }); else blank(g.date);
      };
      document.addEventListener("pfviz:sel", follow);
    }

    select(dflt, { silent: true });
    reserve();
    var ro;
    if (!fig.classList.contains("pf-viz-quiet")) {
      if ("ResizeObserver" in window) {   // shown later, or a new width
        ro = new ResizeObserver(function () { if (fig.isConnected) reserve(); }); ro.observe(fig);
      } else window.addEventListener("resize", reserve);
    }
    // the marks draw once, when they scroll into view; a figure already on screen when this runs was painted
    // whole before the script: it stays as it is (never collapsed and drawn again)
    var r0 = fig.getBoundingClientRect(), seen = r0.height > 0 && r0.bottom > 0 && r0.top < window.innerHeight;
    fig.classList.add("pf-viz-on");
    var io;
    if (motion && !seen && !fig.classList.contains("pf-viz-card") && "IntersectionObserver" in window) {
      io = new IntersectionObserver(function (es) {
        es.forEach(function (en) { if (en.isIntersecting) { fig.classList.add("pf-viz-in"); io.disconnect(); } });
      }, { threshold: 0 });
      io.observe(fig);
    } else fig.classList.add("pf-viz-in", "pf-viz-still");
    // the same choices for a plot drawn by ECharts as for the SVG's pointer: a hover selects, a tap selects (the
    // selected point again: back to the rest), leaving goes back to the rest
    fig.__pfvizPick = function (i, tap) {
      if (tap) { select(i === cur && cur !== dflt ? dflt : i); announce(); } else select(i);
    };
    fig.__pfvizRest = function () { select(dflt, { silent: true }); };
    fig.__pfvizCur = function () { return cur === END ? -1 : cur; };
    fig.__pfvizDestroy = function () {
      cancelPoint(); clearTimeout(liveT);
      if (follow) document.removeEventListener("pfviz:sel", follow);
      if (ro) ro.disconnect(); if (io) io.disconnect();
      window.removeEventListener("resize", reserve);
    };
  }

  function ranges(box) {
    if (box.__pfviz) return;
    box.__pfviz = true;
    var btns = box.querySelectorAll("[data-range]"), scope = box.closest("[data-viz-scope]") || document,
        param = box.getAttribute("data-viz-param") || "r";
    function show(r, save) {
      for (var b = 0; b < btns.length; b++) btns[b].setAttribute("aria-pressed", String(btns[b].getAttribute("data-range") === r));
      var panels = scope.querySelectorAll("[data-range-panel]");
      for (var p = 0; p < panels.length; p++) panels[p].toggleAttribute("hidden", panels[p].getAttribute("data-range-panel") !== r);
      if (save) {
        try { var u = new URL(location.href); u.searchParams.set(param, r); history.replaceState(history.state, "", u); } catch (_) {}
        // the links that carry the choice to the next page (Activités' sport filter keeps the measure)
        var carry = document.querySelectorAll('a[data-viz-carry="' + param + '"]');
        for (var c = 0; c < carry.length; c++) {
          try { var v = new URL(carry[c].href, location.href); v.searchParams.set(param, r); carry[c].href = v.pathname + v.search + v.hash; } catch (_) {}
        }
      }
      scan(scope);   // panels that were hidden get their interaction now
    }
    for (var b = 0; b < btns.length; b++) {
      btns[b].addEventListener("click", function (e) {
        e.preventDefault();   // a GET form's submit: the fallback without JS
        show(this.getAttribute("data-range"), true);
      });
    }
  }

  function phases(box) {
    if (box.__pfphases) return;
    box.__pfphases = true;
    function phaseAt(node) {
      var el = node && node.closest && node.closest('[data-phase]');
      return el && box.contains(el) ? el.getAttribute('data-phase') : null;
    }
    function highlight(key) {
      if (key) box.setAttribute('data-active-phase', key);
      else box.removeAttribute('data-active-phase');
      box.querySelectorAll('[data-phase]').forEach(function (el) {
        el.classList.toggle('is-active', !!key && el.getAttribute('data-phase') === key);
        el.classList.remove('is-tip-dismissed');
      });
    }
    box.addEventListener('pointerover', function (e) { highlight(phaseAt(e.target)); });
    box.addEventListener('pointerout', function (e) {
      highlight(phaseAt(e.relatedTarget) || phaseAt(document.activeElement));
    });
    box.addEventListener('focusin', function (e) { highlight(phaseAt(e.target)); });
    box.addEventListener('focusout', function (e) { highlight(phaseAt(e.relatedTarget)); });
    box.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') highlight(null);   // the highlight goes, the focus stays where it was
    });
  }

  // the plot's px per viewBox unit (--pf-viz-k): interface.css keeps a desktop plot's text at a constant size with it
  // (a 320-unit viewBox drawn 560 px wide would print its axis bigger than the card's title). Layout only, no colour
  var scaleRO = "ResizeObserver" in window ? new ResizeObserver(function (es) {
    es.forEach(function (en) { scaleOf(en.target); });
  }) : null;
  function scaleOf(svg) {
    var vb = svg.viewBox && svg.viewBox.baseVal, w = svg.getBoundingClientRect().width;
    if (vb && vb.width && w) svg.style.setProperty("--pf-viz-k", String(Math.round(w / vb.width * 1e4) / 1e4));
  }
  function scaled(svg) {
    if (svg.__pfk) return;
    svg.__pfk = true; scaleOf(svg);
    if (scaleRO) scaleRO.observe(svg);
  }

  function scan(root) {
    root = root && root.querySelectorAll ? root : document;
    root.querySelectorAll("[data-viz-ranges]").forEach(ranges);
    root.querySelectorAll("figure[data-viz]").forEach(setup);
    root.querySelectorAll("svg.pf-viz-svg").forEach(scaled);
    root.querySelectorAll('.pf-phases').forEach(phases);
    helpState(root);
    infos();
  }

  // A card's (i) on a phone (max-width: 480px, where its tip is a sheet across the screen's foot, over the tab bar): a
  // click opens and closes it (aria-expanded), never the press's hover or focus (shown at the press, the sheet landed
  // under the finger and swallowed the click). Its × closes it, so do Escape (the focus back on its (i)), a click
  // elsewhere and the focus leaving it; an (i) the sheet would cover first scrolls above it (at the page's end, the
  // sheet goes up top instead). It stays until then (WCAG 1.4.13). Wider screens keep the tooltip on hover and focus.
  var sheetMQ = window.matchMedia ? matchMedia("(max-width: 480px)") : null, openHelp = null;
  document.documentElement.classList.add("pf-help-js");   // interface.css: the phone's sheet waits for the click
  function sheetMode() { return !!(sheetMQ && sheetMQ.matches); }
  function helpState(root) {   // the (i)s say whether their sheet is open, on a phone only (a tooltip has no state)
    (root && root.querySelectorAll ? root : document).querySelectorAll(".pf-help-button").forEach(function (b) {
      if (!sheetMode()) b.removeAttribute("aria-expanded");
      else if (!b.hasAttribute("aria-expanded")) b.setAttribute("aria-expanded", "false");
    });
  }
  function closeHelp(refocus) {
    var box = openHelp;
    if (!box) return;
    openHelp = null;
    box.classList.remove("is-open", "is-top");
    var button = box.querySelector(".pf-help-button");
    if (!button) return;
    button.setAttribute("aria-expanded", "false");
    if (refocus && box.isConnected) button.focus({ preventScroll: true });
  }
  function openHelpBox(box) {
    closeHelp(false);
    var button = box.querySelector(".pf-help-button"), tip = box.querySelector(".pf-help-tip");
    if (!button || !tip) return;
    openHelp = box;
    box.classList.add("is-open");
    button.setAttribute("aria-expanded", "true");
    var b = button.getBoundingClientRect(), t = tip.getBoundingClientRect();
    if (b.bottom + 8 > t.top && b.top < t.bottom) {
      window.scrollBy({ top: b.bottom + 12 - t.top, behavior: "instant" });
      b = button.getBoundingClientRect();
      if (b.bottom + 8 > t.top) box.classList.add("is-top");
    }
  }
  document.addEventListener("click", function (e) {
    if (!sheetMode()) return;
    var button = e.target.closest(".pf-help-button");
    if (button) {
      var box = button.closest(".pf-help");
      if (box === openHelp) closeHelp(false); else openHelpBox(box);
      return;
    }
    if (e.target.closest(".pf-help-close")) { closeHelp(true); return; }
    if (openHelp && !openHelp.contains(e.target)) closeHelp(false);
  });
  document.addEventListener("focusin", function (e) {
    if (openHelp && !openHelp.contains(e.target)) closeHelp(false);
  });
  if (sheetMQ) {
    var mqChange = function () { closeHelp(false); helpState(); };
    if (sheetMQ.addEventListener) sheetMQ.addEventListener("change", mqChange); else if (sheetMQ.addListener) sheetMQ.addListener(mqChange);
  }

  // a small (i) beside each chart's name opens its own page of the guide (owner, 2026-12-25: « met plutôt un
  // icône info à côté »). Its letter is drawn by the stylesheet, so the heading still reads as the name alone
  function infos() {
    var guide = document.getElementById("sante-guide");
    if (!guide || !guide.showModal) return;
    var known = {};
    guide.querySelectorAll("[data-note]").forEach(function (n) { known[n.getAttribute("data-note")] = true; });
    document.querySelectorAll(".pf-sante4 :is(.pf-card-h, .pf-health-panel-title)").forEach(function (h) {
      var name = h.textContent.trim();
      if (h.firstElementChild || !known[name]) return;
      var b = document.createElement("button");
      b.type = "button"; b.className = "pf-guide-info";
      b.setAttribute("data-guide-open", "sante-guide"); b.setAttribute("data-guide-only", name);
      b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("aria-label", "Explication : " + name);
      h.textContent = name + "\u00a0"; h.appendChild(b);
    });
  }

  // Santé's guide: the (i) beside the page's title opens its list, the one beside a chart's name (or its line in the
  // list) that chart's page. A native dialog, one history entry a level: the phone's back gesture, its arrow, Escape
  // and a press outside it leave it the same way, and the page under it never changes
  var left = false;   // closed by a change of tab: its history entries are the new page's past
  function guideOf() { return document.getElementById("sante-guide"); }
  function guideState() { return (history.state && history.state.pfGuide) || null; }
  function showGuide(box, only) {
    var page = null, list = box.querySelector(".pf-guide-list");
    if (!list.hidden && box.open) list.setAttribute("data-top", box.scrollTop);
    box.querySelectorAll("[data-note]").forEach(function (n) {
      n.hidden = !(only && n.getAttribute("data-note") === only);
      if (!n.hidden) page = n;
      n.querySelectorAll("details[open]").forEach(function (d) { d.open = false; });
    });
    list.hidden = !!page;
    box.setAttribute("aria-label", page ? only : "Lire mes graphiques");
    if (!box.open) { list.removeAttribute("data-top"); box.showModal(); }
    box.focus({ preventScroll: true });   // the page itself, not its arrow
    box.scrollTop = page ? 0 : +list.getAttribute("data-top") || 0;
  }
  function openGuide(box, only) {
    var at = box.open ? guideState() : null;
    left = false;   // a page kept out of the document never heard its own close
    showGuide(box, only);
    history.pushState(Object.assign({}, history.state, { pfGuide: { only: only || "", depth: at ? at.depth + 1 : 1 } }), "", location.href);
  }
  document.addEventListener("click", function (e) {
    var open = e.target.closest("[data-guide-open]"), box = guideOf();
    if (!box || !box.showModal) return;
    if (open) { if (!box.open) openGuide(box, open.getAttribute("data-guide-only")); return; }
    if (e.target.closest("dialog") !== box) return;
    var item = e.target.closest("[data-guide-page]");
    if (item) { openGuide(box, item.getAttribute("data-guide-page")); return; }
    if (e.target.closest("[data-guide-close]")) { if (guideState()) history.back(); else box.close(); return; }
    if (e.target === box) {
      var r = box.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) box.close();
    }
  });
  window.addEventListener("popstate", function () {
    var box = guideOf(), at = guideState();
    if (!box || !box.open) return;
    if (at) showGuide(box, at.only); else box.close();
  });
  // closed at once (Escape, a press outside): its history entries go with it
  document.addEventListener("close", function (e) {
    var at = guideState();
    if (e.target === guideOf() && at && !left) history.go(-at.depth);
    left = false;
  }, true);
  // another tab while it is open: closed before its page is kept, or it would come back drawn inside the page
  document.addEventListener("pf:leave", function () {
    var box = guideOf();
    if (box && box.open) { left = true; box.close(); }
  });

  // Escape dismisses a shown tip (WCAG 1.4.13) and leaves the focus on its button: the next focus shows it again
  // (a phone's open sheet closes, the focus on its (i))
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    if (openHelp) { closeHelp(true); return; }
    document.querySelectorAll(".pf-help:hover, .pf-help:focus-within, .pf-phase-segment:hover, .pf-phase-segment:focus")
      .forEach(function (el) { el.classList.add("is-tip-dismissed"); });
  });
  document.addEventListener("pointerout", function (e) {
    var tip = e.target.closest(".pf-help, .pf-phase-segment");
    if (tip && !tip.contains(e.relatedTarget)) tip.classList.remove("is-tip-dismissed");
  });
  document.addEventListener("focusin", function (e) {
    var tip = e.target.closest(".pf-help, .pf-phase-segment");
    if (tip) tip.classList.remove("is-tip-dismissed");
  });
  window.PFViz = { scan: scan, dispose: function (root) {
    root.querySelectorAll('figure[data-viz]').forEach(function (fig) { fig.__pfvizDestroy?.(); });
    if (scaleRO) root.querySelectorAll('svg.pf-viz-svg').forEach(function (svg) { scaleRO.unobserve(svg); });
  } };
  // A ring or a bookmarked chart opens every containing disclosure before
  // scrolling. Native summaries stay operable with keyboard and without JS.
  function revealHealth(hash) {
    if (!hash || hash.charAt(0) !== '#') return;
    var target = document.getElementById(hash.slice(1));
    if (!target || !target.closest('.pf-sante4')) return;
    for (var node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
    scan(target);
    requestAnimationFrame(function () { target.scrollIntoView({ block: 'start' }); });
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[href^="#"]');
    if (a && a.closest('.pf-sante4')) revealHealth(a.getAttribute('href'));
  });
  window.addEventListener('hashchange', function () { revealHealth(location.hash); });
  document.addEventListener('htmx:afterSettle', function () { revealHealth(location.hash); });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { revealHealth(location.hash); });
  else revealHealth(location.hash);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { scan(); });
  else scan();
  document.addEventListener("htmx:afterSettle", function (e) { scan(e.target); });
})();
