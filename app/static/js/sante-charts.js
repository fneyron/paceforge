/* Santé's charts, drawn by Apache ECharts (owner, 2026-12-19: « utilise une vraie bibliothèque pour les
   graphiques »). The server prints one box per chart, its data in data-ec-data (services/sante_charts.py); this
   file loads ECharts only on a page that has such a box, draws each in the page's colours (the --pf-* tokens, light
   and dark) and draws again when the theme, the box's width or its data change (a soft tab change or a quiet
   refresh replaces the page's HTML). */
(function () {
  "use strict";
  // ECharts' address, with its own version (app/assets.py), comes from this script's tag (data-echarts)
  var me = document.currentScript, lib = null;
  var src = (me && me.getAttribute("data-echarts")) || "/static/vendor/echarts-6.1.0-pf.min.js";

  // a load that fails (a deploy restarting the server, a phone between networks: the owner's iPhone, 2026-12-21,
  // « ça plante le chargement », 30 jours left empty; again that evening, « de nouveau bug affichage », after the
  // database moved) is tried again after 1, 3, 8, 15 then 30 s; past that, each empty box offers « Réessayer », and
  // coming back online or to the page tries once more
  var RETRY = [1000, 3000, 8000, 15000, 30000];
  function inject(tries, ok, ko) {
    var s = document.createElement("script");
    s.src = tries ? src + (src.indexOf("?") < 0 ? "?" : "&") + "r=" + tries : src;
    s.onload = function () { if (window.echarts) ok(window.echarts); else s.onerror(); };
    s.onerror = function () {
      s.remove();
      if (tries < RETRY.length) setTimeout(function () { inject(tries + 1, ok, ko); }, RETRY[tries]);
      else { lib = null; ko(new Error("echarts")); }
    };
    document.head.appendChild(s);
  }
  function load() {
    if (window.echarts) return Promise.resolve(window.echarts);
    if (lib) return lib;
    lib = new Promise(function (ok, ko) { inject(0, ok, ko); });
    return lib;
  }

  // the page's tokens are « r g b » triplets: rgb(var(--x) / a) in CSS
  function tokens() {
    var cs = getComputedStyle(document.body || document.documentElement);
    function c(name, a) {
      var v = cs.getPropertyValue(name).trim();
      if (!v) return "#888";
      return "rgba(" + v.split(/\s+/).join(",") + "," + (a == null ? 1 : a) + ")";
    }
    return {
      c: c, ink: c("--pf-ink"), muted: c("--pf-gray-600"), line: c("--pf-line"), soft: c("--pf-soft"),
      surface: c("--pf-surface"), accent: c("--pf-accent"), ok: c("--pf-state-ok"), warn: c("--pf-state-warn"),
      sleep: c("--pf-tone-long"), race: c("--pf-tone-race"),
      font: cs.getPropertyValue("--pf-font-text").trim() || "system-ui, sans-serif"
    };
  }

  function hm(h) {
    if (h == null) return "—";
    var m = Math.round(h * 60), hh = Math.floor(m / 60), mm = m % 60;
    return hh ? hh + "h" + String(mm).padStart(2, "0") : mm + " min";
  }

  function base(t) {
    return {
      // drawn at once, never animated: ECharts opens a line behind a clip that widens, and WebKit (the iPhone) does not
      // repaint what the clip uncovers. « 30 jours » stayed in pieces on the first load (owner's capture, 2026-12-24)
      animation: false,
      textStyle: { fontFamily: t.font, color: t.muted, fontSize: 11 },
      tooltip: {
        confine: true, backgroundColor: t.surface, borderColor: t.line, borderWidth: 1, padding: [8, 10],
        textStyle: { color: t.ink, fontSize: 12, fontFamily: t.font },
        // never wider than its chart: ECharts keeps a tip on one line, and a long one made the whole page slide
        // sideways on a phone (owner's capture, 2026-12-24)
        extraCssText: "border-radius: 12px; box-shadow: 0 6px 24px rgba(0,0,0,.12); box-sizing: border-box; " +
          "width: max-content; max-width: min(280px, 100%); white-space: normal; overflow-wrap: anywhere;"
      }
    };
  }

  function axisText(t) { return { color: t.muted, fontSize: 10, fontFamily: t.font }; }

  var build = {
    // 30 jours on one time line (owner, 2026-12-19: « met un meilleur graph »): lengths on a common baseline read
    // better than on a circle (Cleveland & McGill 1984). The night's sleep as bars (left, hours), its VFC against
    // the usual band on top of them (right, ms), the day's training in a strip below; one touch reads the three
    combo: function (d, t) {
      var n = d.labels.length;
      var vals = d.hrv.concat(d.lo, d.hi).filter(function (v) { return v != null; });
      var lo = Math.floor(Math.min.apply(null, vals) / 5) * 5 - 5, hi = Math.ceil(Math.max.apply(null, vals) / 5) * 5 + 5;
      var dots = d.hrv.map(function (v, k) {
        if (v == null) return null;
        var out = d.side[k] === "below" || d.side[k] === "above";
        return { value: v, itemStyle: { color: out ? t.warn : t.ok, borderColor: t.surface, borderWidth: 2 },
                 symbolSize: k === n - 1 ? 12 : 8 };
      });
      var band = d.lo.map(function (v, k) { return v == null || d.hi[k] == null ? null : d.hi[k] - v; });
      var lmax = Math.max(60, Math.max.apply(null, d.load));
      var cat = function (k, labels) {
        return { type: "category", gridIndex: k, data: d.ticks, boundaryGap: true, axisTick: { show: false },
                 axisLine: { show: labels, lineStyle: { color: t.line } },
                 axisLabel: labels ? { ...axisText(t), interval: function (j) { return (n - 1 - j) % 7 === 0; } } : { show: false } };
      };
      return Object.assign(base(t), {
        grid: [{ left: 30, right: 34, top: 22, height: 190 }, { left: 30, right: 34, top: 222, height: 44 }],
        xAxis: [cat(0, false), cat(1, true)],
        yAxis: [
          { gridIndex: 0, min: 0, max: 12, interval: 4, name: "h", nameGap: 6, nameTextStyle: axisText(t),
            axisLabel: axisText(t), splitLine: { lineStyle: { color: t.line } } },
          { gridIndex: 0, min: lo, max: hi, interval: (hi - lo) / 3, position: "right", name: "ms", nameGap: 6,
            nameTextStyle: axisText(t), axisLabel: { ...axisText(t), formatter: function (v) { return Math.round(v); } },
            splitLine: { show: false } },
          { gridIndex: 1, min: 0, max: lmax, axisLabel: { show: false }, splitLine: { show: false } }
        ],
        axisPointer: { link: [{ xAxisIndex: "all" }], lineStyle: { color: t.muted, type: "dashed" } },
        tooltip: Object.assign(base(t).tooltip, {
          trigger: "axis", axisPointer: { type: "shadow", shadowStyle: { color: t.c("--pf-gray-600", 0.08) } },
          formatter: function (ps) {
            var k = ps[0].dataIndex, s = d.side[k];
            var word = s === "in" ? "habituelle" : s === "below" ? "sous l’habituel" : s === "above" ? "au-dessus de l’habituel" : "";
            return "<b>" + d.labels[k] + "</b><br>Sommeil : " + (d.sleep_hm[k] || "—") +
              "<br>VFC : " + (d.hrv[k] == null ? "—" : Math.round(d.hrv[k]) + " ms" + (word ? " · " + word : "")) +
              "<br>Entraînement : " + (d.load_hm[k] || "repos");
          }
        }),
        // no name over the strip: a tall bar ran into it, and the key below the chart says it already (2026-12-24)
        series: [
          { type: "bar", xAxisIndex: 0, yAxisIndex: 0, data: d.sleep, barWidth: "64%", z: 1,
            itemStyle: { color: t.c("--pf-tone-long", 0.28), borderRadius: [3, 3, 0, 0] },
            markLine: { silent: true, symbol: "none", label: { show: false },
                        lineStyle: { color: t.c("--pf-tone-long", 0.7), type: "dashed" }, data: [{ yAxis: 8 }] } },
          { type: "line", xAxisIndex: 0, yAxisIndex: 1, data: d.lo, stack: "band", symbol: "none", silent: true,
            lineStyle: { opacity: 0 }, tooltip: { show: false }, z: 2 },
          { type: "line", xAxisIndex: 0, yAxisIndex: 1, data: band, stack: "band", symbol: "none", silent: true,
            lineStyle: { opacity: 0 }, areaStyle: { color: t.c("--pf-state-ok", 0.16) }, tooltip: { show: false }, z: 2 },
          { type: "line", xAxisIndex: 0, yAxisIndex: 1, data: dots, connectNulls: true, showSymbol: true,
            showAllSymbol: true, symbol: "circle", lineStyle: { color: t.ink, width: 1.6 }, z: 4 },
          { type: "bar", xAxisIndex: 1, yAxisIndex: 2, data: d.load, barWidth: "64%",
            itemStyle: { color: t.race, borderRadius: [2, 2, 0, 0] } }
        ]
      });
    },

    // 30 jours en cercle (owner, 2026-12-19: « le premier radar plutôt »): one slice per day, today at the top,
    // the nights' sleep inside, their VFC against the usual band in the middle, the day's training outside
    ring: function (d, t) {
      var n = d.labels.length, x = d.ticks.slice();
      var vals = d.hrv.concat(d.lo, d.hi).filter(function (v) { return v != null; });
      var lo = Math.floor(Math.min.apply(null, vals) / 5) * 5 - 5, hi = Math.ceil(Math.max.apply(null, vals) / 5) * 5 + 5;
      var smax = Math.max(10, Math.ceil(Math.max.apply(null, d.sleep.map(function (v) { return v || 0; }))));
      // training on a square-root scale: a 5-hour day stays a long bar without flattening the 40-minute ones
      var lmax = Math.sqrt(Math.max(60, Math.max.apply(null, d.load)));
      var step = 360 / n;
      var polars = [["14%", "46%"], ["50%", "72%"], ["76%", "98%"]].map(function (r) {
        return { center: ["50%", "50%"], radius: r };
      });
      var angles = polars.map(function (_, k) {
        return { polarIndex: k, type: "category", data: x, startAngle: 90 - step / 2, clockwise: true, boundaryGap: true,
                 axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
                 axisLabel: { show: false }, axisPointer: { type: "shadow" } };
      });
      var radii = [
        { polarIndex: 0, min: 0, max: smax },
        { polarIndex: 1, min: lo, max: hi },
        { polarIndex: 2, min: 0, max: lmax }
      ].map(function (r) {
        return Object.assign(r, { axisLine: { show: false }, axisTick: { show: false }, axisLabel: { show: false },
                                  splitLine: { show: false } });
      });
      var bandBase = d.lo;
      var band = d.lo.map(function (v, k) { return v == null || d.hi[k] == null ? null : d.hi[k] - v; });
      var dots = d.hrv.map(function (v, k) {
        if (v == null) return [null, k];
        var out = d.side[k] === "below" || d.side[k] === "above";
        return { value: [v, k], itemStyle: { color: out ? t.warn : t.ok, borderColor: t.surface, borderWidth: 1.5 },
                 symbolSize: k === n - 1 ? 11 : 7 };
      });
      var ring = function (k, r, dash) {
        var a = []; for (var i = 0; i < n; i++) a.push(r);
        return { type: "line", coordinateSystem: "polar", polarIndex: k, data: a, symbol: "none", silent: true,
                 smooth: true, lineStyle: { color: dash || t.line, width: 1, type: dash ? "dashed" : "solid" },
                 tooltip: { show: false }, z: 1 };
      };
      var last = d.labels[n - 1];
      return Object.assign(base(t), {
        polar: polars, angleAxis: angles, radiusAxis: radii,
        axisPointer: { link: [{ angleAxisIndex: "all" }] },
        tooltip: Object.assign(base(t).tooltip, {
          trigger: "axis",
          formatter: function (ps) {
            var k = ps[0].dataIndex, s = d.side[k];
            var word = s === "in" ? "habituelle" : s === "below" ? "sous l’habituel" : s === "above" ? "au-dessus de l’habituel" : "";
            return "<b>" + d.labels[k] + "</b><br>Sommeil : " + (d.sleep_hm[k] || "—") +
              "<br>VFC : " + (d.hrv[k] == null ? "—" : Math.round(d.hrv[k]) + " ms" + (word ? " · " + word : "")) +
              "<br>Entraînement : " + (d.load_hm[k] || "repos");
          }
        }),
        graphic: [{ type: "text", left: "center", top: "middle",
                    style: { text: "30 j", fill: t.muted, font: "600 11px " + t.font, textAlign: "center" } },
                  { type: "text", left: "center", top: 0,
                    style: { text: "▼ " + last, fill: t.ink, font: "600 10px " + t.font, textAlign: "center" } }],
        series: polars.map(function (p) {  // each ring's track, so a short bar still reads as part of a circle
          return { type: "pie", radius: p.radius, center: p.center, silent: true, z: 0, label: { show: false },
                   data: [{ value: 1, itemStyle: { color: t.c("--pf-gray-600", 0.06) } }], tooltip: { show: false },
                   animation: false };
        }).concat([
          ring(0, 8, t.c("--pf-tone-long", 0.7)),
          { type: "bar", coordinateSystem: "polar", polarIndex: 0, data: d.sleep, barWidth: "70%",
            itemStyle: { color: t.sleep, borderRadius: 2 } },
          { type: "bar", coordinateSystem: "polar", polarIndex: 1, data: bandBase, stack: "band", barWidth: "100%",
            barGap: "-100%", itemStyle: { color: "transparent" }, silent: true, tooltip: { show: false } },
          { type: "bar", coordinateSystem: "polar", polarIndex: 1, data: band, stack: "band", barWidth: "100%",
            itemStyle: { color: t.c("--pf-accent", 0.14) }, silent: true, tooltip: { show: false } },
          { type: "scatter", coordinateSystem: "polar", polarIndex: 1, data: dots, symbol: "circle", z: 5 },
          { type: "bar", coordinateSystem: "polar", polarIndex: 2, data: d.load.map(function (m) { return m ? Math.sqrt(m) : null; }), barWidth: "42%",
            itemStyle: { color: t.race, borderRadius: 3 } }
        ])
      });
    },

    // the night on a clock axis: a lane per stage (the hypnogram), or one bar for the night; naps on their lane
    hypno: function (d, t) {
      var colour = { awake: t.c("--pf-st-awake"), rem: t.c("--pf-st-rem"), light: t.c("--pf-st-light"),
                     deep: t.c("--pf-st-deep"), night: t.sleep, nap: t.c("--pf-gray-600", 0.5) };
      // a watch scores the night in stints of a minute or two: drawn as they come, a night is a barcode. Read in the
      // 5-minute epochs Oura's hypnogram uses (sleep labs score 30-s epochs, AASM), each epoch takes the stage it
      // mostly holds and the epochs of one stage join into a block; the ring above keeps the exact minutes
      d = epochs(d, 5);
      var after = {}, order = d.segs.map(function (s, k) { return k; })
        .filter(function (k) { return d.segs[k][3] !== "nap"; })
        .sort(function (x, y) { return d.segs[x][0] - d.segs[y][0]; });
      order.forEach(function (k, j) { if (j + 1 < order.length) after[k] = d.segs[order[j + 1]]; });
      return Object.assign(base(t), {
        animation: false,
        grid: { left: 74, right: 10, top: 6, bottom: 22 },
        xAxis: { type: "value", min: 0, max: d.span,
                 axisLabel: Object.assign(axisText(t), { fontSize: 11, customValues: d.ticks.map(function (k) { return k[0]; }),
                   formatter: function (v) {
                     for (var i = 0; i < d.ticks.length; i++) if (Math.abs(d.ticks[i][0] - v) < 1) return d.ticks[i][1];
                     return ""; } }),
                 splitLine: { show: false }, axisLine: { show: false }, axisTick: { show: false } },
        yAxis: { type: "category", data: d.lanes, inverse: true, axisLine: { show: false }, axisTick: { show: false },
                 axisLabel: { color: t.ink, fontSize: 12, fontFamily: t.font } },
        tooltip: { show: false },
        series: [{
          type: "custom", data: d.segs, encode: { x: [0, 1], y: 2 },
          markLine: { silent: true, symbol: "none", label: { show: false }, lineStyle: { color: t.line, type: "solid", width: 1 },
                      data: d.ticks.map(function (k) { return { xAxis: k[0] }; }) },
          // the night read as a staircase (the sleep labs' hypnogram, Apple's and Oura's): each stint a block on its
          // lane, a thin riser to the next one, so a night of short wearable stints reads as one path, not as confetti
          renderItem: function (p, api) {
            var s = d.segs[p.dataIndex], nx = after[p.dataIndex];
            var a = api.coord([s[0], s[2]]), b = api.coord([s[1], s[2]]);
            var h = Math.min(api.size([0, 1])[1] * 0.74, 22);
            var kids = [{ type: "rect", shape: { x: a[0], y: a[1] - h / 2, width: Math.max(b[0] - a[0], 2), height: h, r: 2 },
                          style: { fill: colour[s[3]] || t.sleep } }];
            if (nx && nx[2] !== s[2] && Math.abs(nx[0] - s[1]) <= 1) {
              var c = api.coord([nx[0], nx[2]]);
              kids.unshift({ type: "line", shape: { x1: c[0], y1: a[1], x2: c[0], y2: c[1] },
                             style: { stroke: t.c("--pf-ink", 0.28), lineWidth: 1 } });
            }
            return { type: "group", children: kids };
          }
        }]
      });
    },

    // Santé's cards (pf-viz figures): the night signals, the sleep bars, the charge, the easy runs. The colours are
    // the SVG twin's own (interface.css), so the drawing and the server's SVG never disagree
    viz: function (d, t, el) {
      var svg = el.parentNode.querySelector("svg.pf-viz-svg");
      // the colours were read for every card at once before any drawing (colours(), below): read one by one,
      // between two charts, each read restyled the whole page (seconds with « Réduire les animations »)
      var col = el.__pfCol || colours(el);
      function css(sel, prop, fallback) { var v = col[sel + "|" + prop]; return v || fallback; }
      function probe(cls, prop, fallback) { var v = col[dotted(cls) + "|" + prop]; return v || fallback; }
      var n = d.kind === "dots" ? d.n : (d.v || (d.series && d.series[0].v) || []).length;
      var cats = []; for (var i = 0; i < n; i++) cats.push(i);
      var shown = {}; (d.ticks || []).forEach(function (k) { shown[k[0]] = k[1]; });
      var opt = Object.assign(base(t), {
        animation: false,
        grid: { left: 2, right: 34, top: 10, bottom: 22 },
        xAxis: { type: "category", data: cats, boundaryGap: true, axisTick: { show: false },
                 axisLine: { show: false },
                 axisLabel: Object.assign(axisText(t), { fontSize: 11, interval: function (j) { return shown[j] != null; },
                   formatter: function (v) { return shown[v] || ""; },
                   rich: { today: { color: t.ink, fontWeight: 700 } } }) },
        yAxis: { type: "value", position: "right", splitNumber: 3, scale: true,
                 axisLabel: Object.assign(axisText(t), { fontSize: 11, formatter: function (v) {
                   return Math.abs(v) >= 1000 ? (v / 1000).toLocaleString("fr-FR") + " k" : v.toLocaleString("fr-FR"); } }),
                 splitLine: { lineStyle: { color: t.line } } },
        tooltip: { show: true, trigger: "axis", showContent: false, triggerOn: "mousemove|click",
                   axisPointer: { type: "line", lineStyle: { color: t.muted, type: "dashed", width: 1 } } },
        series: []
      });
      if (d.lohi) {   // the server's span (never narrower than its min_span: noise must not look like a cliff)
        opt.yAxis.min = d.lohi[0]; opt.yAxis.max = d.lohi[1]; opt.yAxis.scale = false;
        if (d.step) opt.yAxis.interval = d.step;   // ends on round values: every line has its number
        else {   // the span's own ends are no round value: neither a number nor a line without one, stuck to the next
          opt.yAxis.axisLabel.showMinLabel = false; opt.yAxis.axisLabel.showMaxLabel = false;
          opt.yAxis.splitLine.showMinLine = false; opt.yAxis.splitLine.showMaxLine = false;
        }
      }
      function split(vals, groups) {   // a line broken where its series (its watch) changes: one series per run
        if (!groups) return [vals];
        var out = [], cur = null, arr = null;
        vals.forEach(function (v, k) {
          if (arr === null || groups[k] !== cur) {
            if (arr) out.push(arr);
            arr = vals.map(function () { return null; }); cur = groups[k];
          }
          arr[k] = v;
        });
        if (arr) out.push(arr);
        return out;
      }
      function band(lo, hi, fill, edge, dashed, z, groups) {
        if (groups) {   // never one band across a change of watch: one band per run, as the server draws it
          var los = split(lo, groups), his = split(hi, groups);
          return los.reduce(function (acc, l, r) { return acc.concat(band(l, his[r], fill, edge, dashed, z, null, r)); }, []);
        }
        var w = lo.map(function (a, k) { return a == null || hi[k] == null ? null : hi[k] - a; });
        var stack = "band" + z + "-" + (arguments[7] || 0);
        return [
          { type: "line", data: lo, stack: stack, symbol: "none", silent: true, z: z,
            lineStyle: { color: edge, width: 1, type: dashed ? "dashed" : "solid" } },
          { type: "line", data: w, stack: stack, symbol: "none", silent: true, z: z,
            lineStyle: { color: edge, width: 1, type: dashed ? "dashed" : "solid" }, areaStyle: { color: fill, opacity: 1 } }
        ];
      }
      var sel = { id: "sel", type: "scatter", data: [], symbolSize: 11, z: 10, silent: true,
                  itemStyle: { color: t.surface, borderColor: t.ink, borderWidth: 2.5 } };
      var ink = css(".pf-viz-line", "stroke", t.ink), dot = css(".pf-viz-dot", "fill", t.muted),
          bandFill = probe("pf-viz-band", "fill", t.c("--pf-accent", 0.14)),
          provFill = probe("pf-viz-band is-prov", "fill", t.c("--pf-accent", 0.08)),
          edge = probe("pf-viz-edge", "stroke", t.line);
      var value = function (k) { return d.v ? d.v[k] : null; };

      if (d.kind === "night") {
        var full = { lo: [], hi: [] }, prov = { lo: [], hi: [] };
        for (i = 0; i < n; i++) {
          var p = d.prov[i];
          full.lo.push(p ? null : d.lo[i]); full.hi.push(p ? null : d.hi[i]);
          prov.lo.push(p ? d.lo[i] : null); prov.hi.push(p ? d.hi[i] : null);
        }
        opt.series = opt.series.concat(band(full.lo, full.hi, bandFill, edge, false, 1, d.groups), band(prov.lo, prov.hi, provFill, edge, true, 2, d.groups));
        // the weigh-ins: one line through them, dashed over a long time without one (viz.joined_mean)
        (d.joined || []).forEach(function (r) {
          var alone = r.pts.length === 1;
          opt.series.push({ type: "line", data: r.pts, symbol: alone ? "rect" : "none", symbolSize: [10, 2], silent: true,
                            z: 4, smooth: r.gap ? 0 : 0.3, smoothMonotone: "x", itemStyle: { color: ink },
                            lineStyle: r.gap ? { color: ink, width: 1.5, type: [2, 5], opacity: 0.5 } : { color: ink, width: 2 } });
        });
        (d.bridges || []).forEach(function (r) {   // a stretch without enough nights for a mean: joined, dashed
          opt.series.push({ type: "line", data: r, symbol: "none", silent: true, z: 3,
                            lineStyle: { color: ink, width: 1.5, type: [2, 5], opacity: 0.5 } });
        });
        // words in the margin on the right of the last day, level with y: never over the marks
        function beside(y, words, dy, small) {
          return { type: "scatter", data: [[n - 1, y]], symbolSize: 0, silent: true, z: 8, label: { show: true,
            formatter: String(words), position: "right", offset: [6, dy], color: t.ok, fontSize: small ? 10 : 11, fontWeight: small ? 400 : 600 } };
        }
        // the mean in the state's green within the usual band, orange where it leaves it on the side that matters:
        // read at a glance, without a sentence (owner, 2026-12-24)
        var judged = d.lo.some(function (v) { return v != null; });
        function out(k) {
          var v = d.mean[k];
          return v != null && (d.bad === "below" ? d.lo[k] != null && v < d.lo[k] : d.bad === "above" && d.hi[k] != null && v > d.hi[k]);
        }
        function tint(m) {
          var ks = []; m.forEach(function (v, k) { if (v != null) ks.push(k); });
          if (!judged) return ink;
          var a = ks[0], z = ks[ks.length - 1], stops = [], was = out(a);
          if (z === a) return was ? t.warn : t.ok;
          stops.push({ offset: 0, color: was ? t.warn : t.ok });
          for (var k = a + 1; k <= z; k++) if (out(k) !== was) {
            var x = (k - 0.5 - a) / (z - a);
            stops.push({ offset: x, color: was ? t.warn : t.ok }); was = !was;
            stops.push({ offset: x, color: was ? t.warn : t.ok });
          }
          stops.push({ offset: 1, color: was ? t.warn : t.ok });
          return stops.some(function (q) { return q.color !== stops[0].color; })
            ? { type: "linear", x: 0, y: 0, x2: 1, y2: 0, colorStops: stops } : stops[0].color;
        }
        if (!d.joined) split(d.mean, d.mgroups).forEach(function (m) {
          var colour = tint(m);
          // a mean with no neighbour (its first day after a long gap) draws no segment: mark it with a dash
          m = m.map(function (v, k) {
            return v != null && m[k - 1] == null && m[k + 1] == null
              ? { value: v, symbol: "rect", symbolSize: [10, 2], itemStyle: { color: judged ? (out(k) ? t.warn : t.ok) : ink } } : v; });
          opt.series.push({ type: "line", data: m, symbol: "none", smooth: 0.3, silent: true, z: 4,
                            lineStyle: { color: colour, width: judged ? 3 : 2 }, connectNulls: false });
        });
        if (judged) {
          // the axis is the usual band itself: its two ends numbered, its name in it, no other line
          opt.yAxis.axisLabel.show = false; opt.yAxis.splitLine.show = false;
          var b = n - 1; while (b > 0 && d.lo[b] == null) b--;
          var edgeText = function (v) { return d.digits ? v.toFixed(d.digits).replace(".", ",") : String(Math.round(v)); };
          var near = (d.hi[b] - d.lo[b]) / (d.lohi[1] - d.lohi[0]) * 124 < 13;   // too thin a band for two numbers
          opt.grid.right = 50;
          opt.series.push(near ? beside((d.lo[b] + d.hi[b]) / 2, edgeText(d.lo[b]) + "–" + edgeText(d.hi[b]), 0)
                               : beside(d.lo[b], edgeText(d.lo[b]), 0));
          if (!near) opt.series.push(beside(d.hi[b], edgeText(d.hi[b]), 0));
          opt.series.push(beside(near ? (d.lo[b] + d.hi[b]) / 2 : d.hi[b], "habituel", -13, true));
          var e = n - 1;   // where it stands today: the number beside the title (none while the week is too thin for a mean)
          if (d.mean[e] != null) opt.series.push({ type: "scatter", data: [[e, d.mean[e]]], symbolSize: 11, silent: true, z: 7,
            itemStyle: { color: out(e) ? t.warn : t.ok, borderColor: t.surface, borderWidth: 2 } });
        }
        opt.series.push({ type: "scatter", data: d.v.map(function (v, k) { return v == null ? null : [k, v]; }),
                          symbolSize: d.dot || 4, z: 5, silent: true, itemStyle: { color: dot } });
        if (d.ref) {   // the usual value: named and numbered on its line, no other number
          opt.yAxis.axisLabel.show = false; opt.yAxis.splitLine.show = false; opt.grid.right = 50;
          opt.series[0].markLine = { silent: true, symbol: "none", data: [{ yAxis: d.ref[0] }],
            lineStyle: { color: t.ok, type: "dashed" }, label: { show: false } };
          opt.series.push(beside(d.ref[0], d.ref[0].toLocaleString("fr-FR", { maximumFractionDigits: 1 }), 0), beside(d.ref[0], "habituel", -13, true));
        }
        opt.pick = { at: function (k) { return k; }, back: function (k) {   // the measured day nearest the finger: a day without one says nothing (« — »)
          for (var g = 0; g < n; g++) {
            if (d.v[k - g] != null) return k - g;
            if (d.v[k + g] != null) return k + g;
          }
          return k;
        } };
      } else if (d.kind === "bars") {
        opt.yAxis.min = 0; opt.yAxis.max = d.clip != null ? d.clip : d.top; opt.yAxis.scale = false;
        if ((d.lines || []).length) {   // the server's labelled lines (« 8 h », « 4 h ») are the axis: no other numbers
          opt.yAxis.axisLabel.show = false; opt.yAxis.splitLine.show = false;
        }
        var keys = [];
        (d.phases || []).forEach(function (pp) { (pp || []).forEach(function (q) { if (keys.indexOf(q[0]) < 0) keys.push(q[0]); }); });
        var order = ["light", "deep", "rem", "awake"].filter(function (k) { return keys.indexOf(k) >= 0; })
          .concat(keys.filter(function (k) { return ["light", "deep", "rem", "awake"].indexOf(k) < 0; }));
        var plain = d.v.map(function (v, k) { return d.phases && d.phases[k] ? null : v; });
        var bw = n > 40 ? "70%" : "62%";
        opt.series.push({ type: "bar", stack: "day", data: plain.map(function (v, k) {
          if (v == null) return null;
          var c = probe("pf-viz-bar " + (d.cls[k] || ""), "fill", t.c("--pf-accent"));
          return { value: v, itemStyle: { color: c, borderRadius: d.stack && d.stack[k] ? 0 : [3, 3, 0, 0],
                   decal: d.est[k] ? { symbol: "rect", dashArrayX: [1, 0], dashArrayY: [2, 3], rotation: -0.7, color: "rgba(255,255,255,.45)" } : null } };
        }), barWidth: bw, silent: true });
        order.forEach(function (key, o) {
          opt.series.push({ type: "bar", stack: "day", barWidth: bw, silent: true,
            itemStyle: { color: t.c("--pf-st-" + key), borderRadius: o === order.length - 1 && !d.stack ? [3, 3, 0, 0] : 0 },
            data: d.v.map(function (v, k) {
              var pp = d.phases && d.phases[k]; if (!pp) return null;
              for (var j = 0; j < pp.length; j++) if (pp[j][0] === key) return pp[j][1];
              return null; }) });
        });
        if (d.stack) opt.series.push({ type: "bar", stack: "day", barWidth: bw, silent: true,
          itemStyle: { color: probe("pf-viz-bar-top", "fill", t.c("--pf-tone-long", 0.45)), borderRadius: [3, 3, 0, 0] }, data: d.stack });
        var marks = [];
        if (d.ref) marks.push({ yAxis: d.ref[0], label: { show: false }, lineStyle: { color: t.muted, type: "dashed" } });
        (d.lines || []).forEach(function (l) { marks.push({ yAxis: l[0], label: { show: true, formatter: l[1], position: "end", color: t.muted, fontSize: 10 },
                                                           lineStyle: { color: t.line, type: "solid" } }); });
        if (marks.length) opt.series[0].markLine = { silent: true, symbol: "none", data: marks };
        if (d.trend) split(d.trend, d.groups).forEach(function (m) {
          opt.series.push({ type: "line", data: m, symbol: "none", smooth: 0.3, silent: true, z: 6, lineStyle: { color: ink, width: 2 } });
        });
        if (d.targets) opt.series.push({ type: "line", data: d.targets, symbol: "none", silent: true, z: 6,
          lineStyle: { color: t.muted, width: 1.2, type: "dashed" } });
        if (d.today != null) shown[d.today] = shown[d.today] != null ? "{today|" + shown[d.today] + "}" : null;
        sel = null;
        opt.pick = { at: function (k) { return k; }, back: function (k) { return k; } };
      } else if (d.kind === "dots") {
        opt.series = opt.series.concat(band(d.lo, d.hi, bandFill, edge, false, 1));
        opt.series.push({ type: "scatter", silent: true, z: 5, symbolSize: d.line ? 5 : 7,
          data: d.pts.map(function (q) { return { value: [q[0], q[1]], itemStyle: q[2] ? { color: "transparent", borderColor: dot, borderWidth: 1.5 } : { color: dot } }; }) });
        if (d.line) opt.series.push({ type: "line", data: d.line, symbol: "none", smooth: 0.3, silent: true, z: 6,
          lineStyle: { color: css(".pf-viz-trend, .is-trend", "stroke", t.ok), width: 2.4 } });
        value = function (k) { return d.pts[k] ? d.pts[k][1] : null; };
        opt.pick = {
          at: function (k) { return d.pts[k] ? d.pts[k][0] : null; },
          back: function (day) {   // the run nearest that day
            var best = -1, gap = 1e9;
            d.pts.forEach(function (q, k) { var g = Math.abs(q[0] - day); if (g < gap) { gap = g; best = k; } });
            return best;
          }
        };
      } else if (d.kind === "lines") {
        var paths = svg ? svg.querySelectorAll("path.pf-viz-line") : [];
        d.series.forEach(function (sr, k) {
          var pth = paths[k], st = pth ? getComputedStyle(pth) : null;
          opt.series.push({ type: "line", data: sr.v, symbol: "none", smooth: 0.25, silent: true, z: 4 + k,
            lineStyle: { color: st ? st.stroke : ink, width: st ? parseFloat(st.strokeWidth) || 2 : 2,
                         type: st && st.strokeDasharray && st.strokeDasharray !== "none" ? "dashed" : "solid" } });
        });
        sel = null;
        opt.pick = { at: function (k) { return k; }, back: function (k) { return k; } };
      }
      if (sel) opt.series.push(sel);
      opt.selValue = sel ? value : null;
      return opt;
    },

    // Récupération ce matin: each signal in % of the usual (100 %), the 70 threshold
    // Sommeil et VFC: one point per night, the usual VFC band
    // Volume: the 12 weeks, easy and intense stacked, the complete weeks' mean
    weeks: function (d, t) {
      return Object.assign(base(t), {
        grid: { left: 40, right: 8, top: 14, bottom: 24 },
        xAxis: { type: "category", data: d.labels, axisTick: { show: false }, axisLine: { lineStyle: { color: t.line } },
                 axisLabel: { ...axisText(t), interval: function (j) { return j % 4 === 3 || j === 0; } } },
        yAxis: { type: "value", splitNumber: 3, axisLabel: { ...axisText(t), formatter: function (v) { return v ? hm(v / 60) : "0"; } },
                 splitLine: { lineStyle: { color: t.line } } },
        tooltip: Object.assign(base(t).tooltip, { trigger: "axis", axisPointer: { type: "shadow" },
                                                   formatter: function (ps) { return d.titles[ps[0].dataIndex]; } }),
        series: [
          { type: "bar", stack: "w", data: d.easy, barWidth: "58%", itemStyle: { color: t.ok },
            markLine: d.mean ? { silent: true, symbol: "none", lineStyle: { color: t.muted, type: "dashed" },
                                 label: { formatter: d.mean_label, color: t.ink, fontWeight: 600, fontSize: 11, position: "insideEndTop" },
                                 data: [{ yAxis: d.mean }] } : undefined },
          { type: "bar", stack: "w", data: d.hard, barWidth: "58%", itemStyle: { color: t.warn, borderRadius: [3, 3, 0, 0] } }
        ]
      });
    },

    // Forme de coureur: the critical speed's pace, a point a week; faster is higher (the axis inverted)
    pace: function (d, t) {
      function mmss(v) { v = Math.round(v); return Math.floor(v / 60) + ":" + String(v % 60).padStart(2, "0"); }
      var vals = d.pace.filter(function (v) { return v != null; });
      var lo = Math.floor((Math.min.apply(null, vals) - 5) / 10) * 10, hi = Math.ceil((Math.max.apply(null, vals) + 5) / 10) * 10;
      return Object.assign(base(t), {
        grid: { left: 40, right: 10, top: 12, bottom: 24 },
        xAxis: { type: "category", data: d.labels, boundaryGap: false, axisTick: { show: false },
                 axisLine: { lineStyle: { color: t.line } },
                 axisLabel: { ...axisText(t), interval: function (j) { return j % 5 === 0 || j === d.labels.length - 1; } } },
        yAxis: { type: "value", inverse: true, min: lo, max: hi, splitNumber: 3,
                 axisLabel: { ...axisText(t), formatter: mmss }, splitLine: { lineStyle: { color: t.line } } },
        tooltip: Object.assign(base(t).tooltip, { trigger: "axis", formatter: function (ps) { return d.titles[ps[0].dataIndex]; } }),
        series: [{ type: "line", data: d.pace, connectNulls: true, smooth: 0.3, symbol: "circle", symbolSize: 6,
                   lineStyle: { color: t.accent, width: 2.5 }, itemStyle: { color: t.accent },
                   areaStyle: { color: t.c("--pf-accent", 0.08), origin: "end" } }]
      });
    },

    // Fin de sortie longue: the speed held hard after 90 min, in % of the critical speed, a point a long run at its
    // date: side by side, two runs a day apart and two runs two months apart looked the same (owner's capture, 2026-12-24)
    late: function (d, t) {
      var at = d.days.map(function (s) { return Date.parse(s) / 864e5; }), end = at[at.length - 1];
      var pad = Math.max(1, (end - at[0]) * 0.05), room = (end - at[0]) * 0.16, named = {}, prev = end;
      named[end] = d.labels[at.length - 1];   // the last run's date first, then those with room beside the next one
      for (var i = at.length - 2; i >= 0; i--) if (prev - at[i] >= room && prev > at[i]) { named[at[i]] = d.labels[i]; prev = at[i]; }
      var least = Math.min.apply(null, d.share) - 1, most = Math.max.apply(null, d.share) + 1;
      var step = most - least > 30 ? 20 : most - least > 15 ? 10 : 5;   // round ends: every line its number, evenly apart
      var lo = Math.floor(least / step) * step, hi = Math.ceil(most / step) * step;
      return Object.assign(base(t), {
        grid: { left: 40, right: 10, top: 12, bottom: 24 },
        xAxis: { type: "value", min: at[0] - pad, max: end + pad, axisTick: { show: false }, splitLine: { show: false },
                 axisLine: { lineStyle: { color: t.line } },
                 axisLabel: Object.assign(axisText(t), { customValues: Object.keys(named).map(Number),
                                                         formatter: function (v) { return named[v] || ""; } }) },
        yAxis: { type: "value", min: lo, max: hi, interval: step, axisLine: { show: false }, axisTick: { show: false },
                 axisLabel: { ...axisText(t), formatter: "{value} %" }, splitLine: { lineStyle: { color: t.line } } },
        tooltip: Object.assign(base(t).tooltip, { trigger: "axis", formatter: function (ps) { return d.titles[ps[0].dataIndex]; } }),
        series: [{ type: "line", data: d.share.map(function (v, k) { return [at[k], v]; }), symbol: "circle", symbolSize: 7,
                   lineStyle: { color: t.accent, width: 2.5 }, itemStyle: { color: t.accent } }]
      });
    },

    // Après l'effort: what is left of a load in the VFC, day after day, and the range of the fit
    decay: function (d, t) {
      return Object.assign(base(t), {
        grid: { left: 40, right: 10, top: 12, bottom: 24 },
        xAxis: { type: "category", data: d.left.map(function (_, k) { return k ? "J+" + k : "J"; }), boundaryGap: false,
                 axisTick: { show: false }, axisLine: { lineStyle: { color: t.line } }, axisLabel: { ...axisText(t), interval: 1 } },
        yAxis: { type: "value", min: 0, max: 100, interval: 50, axisLabel: { ...axisText(t), formatter: "{value} %" },
                 splitLine: { lineStyle: { color: t.line } } },
        tooltip: Object.assign(base(t).tooltip, { trigger: "axis", formatter: function (ps) { return d.titles[ps[0].dataIndex]; } }),
        series: [
          { type: "line", data: d.low, stack: "range", symbol: "none", silent: true, smooth: 0.2, lineStyle: { opacity: 0 } },
          { type: "line", data: d.high.map(function (v, k) { return v - d.low[k]; }), stack: "range", symbol: "none",
            silent: true, smooth: 0.2, lineStyle: { opacity: 0 }, areaStyle: { color: t.c("--pf-accent", 0.16) } },
          { type: "line", data: d.left, symbol: "none", smooth: 0.2, lineStyle: { color: t.accent, width: 2.5 },
            itemStyle: { color: t.accent } }
        ]
      });
    },

    // Réserve D′: the reserve left above critical speed, % of D′, along the last hard run (minutes)
    reserve: function (d, t) {
      var lo = Math.min(0, Math.floor(Math.min.apply(null, d.share) / 25) * 25);
      return Object.assign(base(t), {
        grid: { left: 40, right: 10, top: 12, bottom: 24 },
        xAxis: { type: "value", min: 0, max: Math.ceil(d.minutes[d.minutes.length - 1]), splitNumber: 4,
                 axisLine: { lineStyle: { color: t.line } }, splitLine: { show: false },
                 axisLabel: { ...axisText(t), formatter: "{value} min" } },
        yAxis: { type: "value", min: lo, max: 100, interval: 25,
                 axisLabel: { ...axisText(t), formatter: "{value} %" }, splitLine: { lineStyle: { color: t.line } } },
        tooltip: Object.assign(base(t).tooltip, { trigger: "axis", formatter: function (ps) { return d.titles[ps[0].dataIndex]; } }),
        series: [{ type: "line", data: d.minutes.map(function (m, i) { return [m, d.share[i]]; }), showSymbol: false,
                   lineStyle: { color: t.accent, width: 2 }, areaStyle: { color: t.c("--pf-accent", 0.12) },
                   markLine: { silent: true, symbol: "none", data: [{ yAxis: 0 }],
                               lineStyle: { color: t.line, type: "dashed" }, label: { show: false } } }]
      });
    },

    // Calendrier: 12 weeks, a square a day, its shade its minutes
    // Charge cumulée (owner, 2026-12-21): the Entraînement % a point a week, against the 80–130 % reference
    load: function (d, t) {
      var n = d.pct.length, warn = t.warn, low = t.c("--pf-gray-500"), iv = d.top > 250 ? 100 : 50;
      return Object.assign(base(t), {
        grid: { left: 10, right: 50, top: 10, bottom: 22 },
        xAxis: { type: "category", data: d.labels, boundaryGap: false, axisTick: { show: false },
                 axisLine: { lineStyle: { color: t.line } },
                 axisLabel: { ...axisText(t), interval: 0, formatter: function (v, j) { return d.months[j] || ""; } } },
        yAxis: { type: "value", position: "right", min: 0, interval: iv, max: Math.ceil(d.top / iv) * iv,
                 axisLabel: { ...axisText(t), formatter: function (v) { return v === 100 ? "habituel" : v === 0 ? "" : v + " %"; } },
                 splitLine: { show: false } },
        tooltip: Object.assign(base(t).tooltip, { trigger: "axis", formatter: function (ps) { return d.titles[ps[0].dataIndex]; },
                                                   axisPointer: { type: "line", lineStyle: { color: t.muted, type: "dashed", width: 1 } } }),
        visualMap: { show: false, type: "piecewise", dimension: 1, seriesIndex: 0,
                     pieces: [{ lt: d.lo, color: low }, { gte: d.lo, lte: d.hi, color: t.ink }, { gt: d.hi, color: warn }] },
        series: [{ type: "line", data: d.pct, symbol: "circle", symbolSize: 7, z: 5, lineStyle: { width: 2.5 },
                   markArea: { silent: true, itemStyle: { color: t.c("--pf-state-ok", 0.16) },
                               data: [[{ yAxis: d.lo }, { yAxis: d.hi }]] },
                   markLine: { silent: true, symbol: "none", label: { show: false },
                               lineStyle: { color: t.muted, type: "dashed", width: 1 }, data: [{ yAxis: 100 }] },
                   markPoint: { silent: true, symbol: "circle", symbolSize: 11,
                                itemStyle: { color: t.surface, borderWidth: 2.5,
                                             borderColor: d.pct[n - 1] > d.hi ? warn : d.pct[n - 1] < d.lo ? low : t.ink },
                                label: { show: false }, data: [{ coord: [n - 1, d.pct[n - 1]] }] } }]
      });
    },

    // the night's phases as a ring, its times in the middle
    donut: function (d, t) {
      var colour = { awake: "--pf-st-awake", light: "--pf-st-light", deep: "--pf-st-deep", rem: "--pf-st-rem" };
      return Object.assign(base(t), {
        tooltip: { show: false },
        title: { text: d.top, subtext: d.bottom, left: "center", top: "34%", itemGap: 4,
                 textStyle: { color: t.ink, fontSize: 17, fontWeight: 700, fontFamily: t.font },
                 subtextStyle: { color: t.muted, fontSize: 12, fontFamily: t.font } },
        series: [{ type: "pie", radius: ["66%", "96%"], silent: true, label: { show: false }, startAngle: 90,
                   padAngle: d.parts.length > 1 ? 2 : 0, itemStyle: { borderRadius: 4 },
                   data: d.parts.map(function (p) { return { value: p.min, name: p.name, itemStyle: { color: t.c(colour[p.key] || "--pf-accent") } }; }) }]
      });
    }
  };

  var charts = [];

  // a pf-viz card's colours, from its SVG twin (interface.css): the classes it draws, and a throwaway twin for the
  // ones it may not draw. Done for every card in one pass (prepare): the page restyles once, not once per read
  var READS = [[".pf-viz-line", "stroke"], [".pf-viz-dot", "fill"], [".pf-viz-trend, .is-trend", "stroke"]],
      PROBES = [["pf-viz-band", "fill"], ["pf-viz-band is-prov", "fill"], ["pf-viz-edge", "stroke"], ["pf-viz-bar-top", "fill"]];
  function dotted(cls) { return "." + cls.split(" ").filter(Boolean).join("."); }
  function probes(el) {   // the card's own: one per kind of bar it draws
    var out = PROBES.slice();
    try {
      var d = JSON.parse(el.getAttribute("data-ec-data"));
      if (d.kind === "bars" && d.cls) d.cls.filter(function (c, k, a) { return a.indexOf(c) === k; })
        .forEach(function (c) { out.push([("pf-viz-bar " + (c || "")).trim(), "fill"]); });
    } catch (_) {}
    return out;
  }
  function real(v) { return v && v !== "none" && v !== "rgba(0, 0, 0, 0)" ? v : null; }
  function plant(el) {
    var svg = el.parentNode && el.parentNode.querySelector("svg.pf-viz-svg");
    if (!svg) return [];
    return probes(el).map(function (q) {
      var r = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      r.setAttribute("class", q[0]); r.setAttribute("data-pf-probe", ""); svg.appendChild(r); return r;
    });
  }
  function colours(el, planted) {
    var svg = el.parentNode && el.parentNode.querySelector("svg.pf-viz-svg"), out = {};
    if (!svg) return out;
    var own = !planted, rs = planted || plant(el);
    READS.forEach(function (q) { var e = svg.querySelector(q[0]); var v = e && real(getComputedStyle(e)[q[1]]); if (v) out[q[0] + "|" + q[1]] = v; });
    probes(el).forEach(function (q, k) { var v = rs[k] && real(getComputedStyle(rs[k])[q[1]]); if (v) out[dotted(q[0]) + "|" + q[1]] = v; });
    if (own) rs.forEach(function (r) { r.remove(); });
    return out;
  }
  function prepare(boxes) {   // writes, then reads, then writes: one restyle for all the cards
    var viz = [].filter.call(boxes, function (el) { return el.getAttribute("data-ec") === "viz" && stale(el); });
    var planted = viz.map(plant);
    viz.forEach(function (el, k) { el.__pfCol = colours(el, planted[k]); });
    planted.forEach(function (rs) { rs.forEach(function (r) { r.remove(); }); });
    return function () { viz.forEach(function (el) { el.__pfCol = null; }); };
  }
  // the classes a colour may depend on (the theme): not the marks other pages leave on the document
  function look() {
    return (document.documentElement.className + "|" + document.body.className)
      .replace(/(^|[\s|])pf-(cal-js|help-js|sheet-open|sliding|chat-open)(?=[\s|]|$)/g, "$1").replace(/\s+/g, " ").trim();
  }
  function stale(el) {
    var key = el.getAttribute("data-ec") + "|" + el.getAttribute("data-ec-data") + "|" + look();
    var chart = window.echarts && window.echarts.getInstanceByDom(el);
    return !(chart && el.__pfEcKey === key && el.querySelector("svg, canvas"));
  }

  function draw(el, ec) {
    var kind = el.getAttribute("data-ec"), raw = el.getAttribute("data-ec-data");
    if (!build[kind] || !raw) return;
    var key = kind + "|" + raw + "|" + look();
    var chart = ec.getInstanceByDom(el);
    if (chart && el.__pfEcKey === key && el.querySelector("svg, canvas")) return;
    if (chart) chart.dispose();
    chart = ec.init(el, null, { renderer: "svg" });
    var option = build[kind](JSON.parse(raw), tokens(), el);
    var pick = option.pick, selValue = option.selValue;
    delete option.pick; delete option.selValue;
    chart.setOption(option);
    el.__pfEcKey = key;
    if (kind === "viz") follow(el, chart, pick, selValue);
    deaf(chart);
    touches(el);
    if (el.parentNode && el.parentNode.classList.contains("pf-tl-wrap")) {  // the SVG's twin: show the drawing
      el.parentNode.classList.add("has-ec");
      chart.resize();
    }
    if (charts.indexOf(chart) < 0) charts.push(chart);
    if (window.ResizeObserver && !el.__pfEcRo) {
      el.__pfEcRo = new ResizeObserver(function () { var c = ec.getInstanceByDom(el); if (c && el.clientWidth && (c.getWidth() !== el.clientWidth || c.getHeight() !== el.clientHeight)) c.resize(); });   // a page shown again: the same size, nothing to draw
      el.__pfEcRo.observe(el);
    }
  }

  // The finger on a chart, as on the SVG (pf-viz.js): a tap or a sideways drag reads a day, a vertical swipe scrolls
  // the page and chooses nothing. ECharts takes the first touch as a choice: scrolling left days chosen all down the
  // page (owner's capture, 2026-12-24: « 12 oct. », « — »). It hears no touch (deaf), only what they turn out to mean.
  // The page still hears them all: the slide back (back.js) may start over a chart
  var SLOP = 8, EDGE = 24;   // EDGE: back.js's
  function deaf(chart) {
    var proxy = chart.getZr().handler.proxy, hear = proxy.trigger;
    proxy.trigger = function (name, e) {   // touch events, or a finger's pointer events (Edge)
      if (e && (/^touch/.test(e.type) || e.pointerType === "touch")) return this;
      return hear.apply(this, arguments);
    };
  }
  function touches(el) {
    if (el.__pfEcTouch) return;
    el.__pfEcTouch = true;
    var from = null;
    function send(names, touch) {
      var chart = window.echarts && window.echarts.getInstanceByDom(el), box = el.getBoundingClientRect();
      if (chart) names.forEach(function (name) {
        chart.getZr().handler.dispatch(name, { type: name, zrX: touch.clientX - box.left, zrY: touch.clientY - box.top });
      });
    }
    function on(type, run) {
      el.addEventListener(type, function (e) {
        if (e.target.closest && e.target.closest(".pf-ec-retry")) return;
        run(e);
      }, { passive: type !== "touchend" });
    }
    on("touchstart", function (e) {
      var p = e.touches[0];
      from = e.touches.length === 1 && p.clientX > EDGE ? { x: p.clientX, y: p.clientY, way: null } : null;
    });
    on("touchmove", function (e) {
      var p = e.touches[0];
      if (!from) return;
      if (!from.way) {
        var dx = Math.abs(p.clientX - from.x), dy = Math.abs(p.clientY - from.y);
        if (Math.max(dx, dy) <= SLOP) return;
        from.way = dx > dy ? "scrub" : "scroll";
      }
      if (from.way === "scrub") { held = true; send(["mousemove"], p); }
    });
    on("touchend", function (e) {
      var tap = from && !from.way, p = e.changedTouches[0];
      from = null;
      if (!tap) return;
      if (e.cancelable) e.preventDefault();   // no mouse events made up from this touch: it is handled here
      held = true;
      send(["mousedown", "mousemove", "mouseup"], p);
      setTimeout(function () { send(["click"], p); }, 60);   // once the point is chosen: the same one again lets it go
    });
    on("touchcancel", function () { from = null; });
  }

  // a touch anywhere else lets go of what a finger chose: back to the averages, no tip left open
  var held = false;
  document.addEventListener("touchstart", function (e) {
    if (!held) return;
    held = false;
    charts.forEach(function (c) {
      if (c.isDisposed()) return;
      var fig = c.getDom().closest("figure[data-viz]");
      if ((fig || c.getDom()).contains(e.target)) { held = true; return; }
      c.dispatchAction({ type: "hideTip" });
      if (fig && fig.__pfvizRest) fig.__pfvizRest();
    });
  }, { capture: true, passive: true });

  function epochs(d, step) {
    var stages = d.segs.filter(function (s) { return s[3] !== "nap" && s[3] !== "night"; });
    if (stages.length < 2) return d;
    var lo = Math.min.apply(null, stages.map(function (s) { return s[0]; })),
        hi = Math.max.apply(null, stages.map(function (s) { return s[1]; })), out = [];
    for (var a = lo; a < hi; a += step) {
      var b = Math.min(a + step, hi), held = {}, best = null;
      stages.forEach(function (s) {
        var o = Math.min(b, s[1]) - Math.max(a, s[0]);
        if (o > 0) { var k = s[2] + "|" + s[3]; held[k] = (held[k] || 0) + o; if (!best || held[k] > held[best]) best = k; }
      });
      if (!best || held[best] < (b - a) / 2 && Object.keys(held).reduce(function (t, k) { return t + held[k]; }, 0) < (b - a) / 2) continue;
      var lane = +best.split("|")[0], cls = best.split("|")[1], last = out[out.length - 1];
      if (last && last[2] === lane && last[3] === cls && Math.abs(last[1] - a) < 0.01) last[1] = b;
      else out.push([a, b, lane, cls]);
    }
    return Object.assign({}, d, { segs: out.concat(d.segs.filter(function (s) { return s[3] === "nap" || s[3] === "night"; })) });
  }

  // a pf-viz figure drawn here: the pointer on the chart chooses the figure's point (its readout, its keyboard, its
  // group: pf-viz.js), and the chart shows the point the figure chose
  function follow(el, chart, pick, value) {
    var fig = el.closest("figure[data-viz]"), plot = el.parentNode, quiet = false, touched = false;
    if (!fig || !pick) return;
    plot.classList.add("has-ec");
    chart.resize();
    function show(i) {
      var k = i >= 0 ? pick.at(i) : null;
      quiet = true;
      if (k == null) chart.dispatchAction({ type: "hideTip" });
      else chart.dispatchAction({ type: "showTip", x: 0, y: 0, dataIndex: k, seriesIndex: 0 });
      if (value) {
        var v = k != null ? value(i) : null;
        chart.setOption({ series: [{ id: "sel", data: v != null ? [[k, v]] : [] }] }, { lazyUpdate: true, silent: true });
      }
      quiet = false;
    }
    chart.on("updateAxisPointer", function (e) {
      if (quiet || !touched || !fig.__pfvizPick) return;
      var info = e.axesInfo && e.axesInfo[0];
      if (!info || info.value == null) return;
      var i = pick.back(info.value);
      if (i != null && i >= 0) {
        last = i; fig.__pfvizPick(i, false);
        // the finger between two measures: the line goes to the one that is read
        if (pick.at(i) !== info.value) setTimeout(function () { if (!chart.isDisposed() && fig.__pfvizCur && fig.__pfvizCur() === i) show(i); }, 0);
      }
    });
    var zr = chart.getZr(), last = null, before = null;
    zr.on("mousemove", function () { touched = true; });
    zr.on("mousedown", function () { touched = true; before = fig.__pfvizCur ? fig.__pfvizCur() : null; });
    // a tap on the point already chosen gives the figure back its resting readout, as a tap on the SVG does
    zr.on("click", function () {
      if (last != null && last === before && fig.__pfvizPick) { fig.__pfvizPick(last, true); touched = false; }
    });
    zr.on("globalout", function () { if (touched && fig.__pfvizRest) { touched = false; fig.__pfvizRest(); } });
    if (!el.__pfEcFollow) {
      el.__pfEcFollow = function (e) { var c = window.echarts && window.echarts.getInstanceByDom(el); if (c) el.__pfEcShow(e.detail.i); };
      fig.addEventListener("pfviz:selected", el.__pfEcFollow);
    }
    el.__pfEcShow = show;
    show(fig.__pfvizCur ? fig.__pfvizCur() : -1);
  }

  // a box left without a drawing (ECharts never came, or its chart failed) says so and offers to try again, rather
  // than a blank card under its legend
  function failed(el, on) {
    var note = el.querySelector(".pf-ec-retry");
    el.classList.toggle("is-ec-failed", on);
    if (!on) { if (note) note.remove(); return; }
    if (note) return;
    note = document.createElement("button");
    note.type = "button"; note.className = "pf-ec-retry";
    note.textContent = "Graphique non chargé · Réessayer";
    note.addEventListener("click", function () { note.textContent = "Chargement…"; scan(); });
    el.appendChild(note);
  }

  var run = 0, SLICE_MS = 16;
  function one(el, ec) {
    var ok = true, kind = el.getAttribute("data-ec");
    if (!document.contains(el)) return;
    try { draw(el, ec); } catch (e) { ok = false; if (window.console) console.error("pf-chart", kind, e); }
    failed(el, !ok || (build[kind] && !el.querySelector("svg, canvas")));
  }
  function inOrder(boxes) {   // the cards on the screen first
    var seen = [], later = [];
    [].forEach.call(boxes, function (el) {
      var r = el.getBoundingClientRect();
      (r.bottom > 0 && r.top < window.innerHeight && r.width ? seen : later).push(el);
    });
    return seen.concat(later);
  }

  function scan() {
    var boxes = document.querySelectorAll("[data-ec]");
    // (a page left but kept, tab-navigation.js, keeps its charts too)
    charts = charts.filter(function (c) { if (c.isDisposed() || (!document.contains(c.getDom()) && !c.getDom().closest("#main-content"))) { if (!c.isDisposed()) c.dispose(); return false; } return true; });
    if (!boxes.length) return;
    var mine = ++run;
    load().then(function (ec) {
      if (mine !== run) return;   // a later scan reads the whole page again
      var done = prepare(boxes), rest = inOrder(boxes);
      // the page answers between two cards: drawn in one go, Santé ignored the finger until the last of them
      (function next() {
        var until = performance.now() + SLICE_MS;
        if (mine !== run) return;   // the later scan has read the colours again: it clears them
        while (rest.length && (document.hidden || performance.now() < until)) one(rest.shift(), ec);
        if (rest.length) setTimeout(next, 0); else done();
      })();
    }).catch(function () { for (var i = 0; i < boxes.length; i++) failed(boxes[i], true); });
  }

  window.PFCharts = { scan: scan };
  function all() { scan(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", all); else all();
  document.addEventListener("pf:tabchange", all);
  document.addEventListener("pf:tabupdated", all);
  // the app's refresh (refresh.js applyDocument: opening the app, pulling down) puts a new page in, its boxes empty:
  // without this, « 30 jours » stayed blank on the owner's iPhone, under its legend (2026-12-22, « Pas les graphs »)
  document.addEventListener("pf:refreshed", all);
  document.addEventListener("htmx:afterSettle", all);
  window.addEventListener("online", all);
  window.addEventListener("pageshow", function (e) { if (e.persisted) all(); });
  document.addEventListener("visibilitychange", function () { if (!document.hidden) all(); });
  // the theme: a class on <html> or <body>, or the system's
  var mo = new MutationObserver(all);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  if (document.body) mo.observe(document.body, { attributes: true, attributeFilter: ["class"] });
  if (window.matchMedia) {
    var mq = matchMedia("(prefers-color-scheme: dark)");
    if (mq.addEventListener) mq.addEventListener("change", all);
  }
})();
