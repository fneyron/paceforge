/* Santé's charts, drawn by Apache ECharts (owner, 2026-12-19: « utilise une vraie bibliothèque pour les
   graphiques »). The server prints one box per chart, its data in data-ec-data (services/sante_charts.py); this
   file loads ECharts only on a page that has such a box, draws each in the page's colours (the --pf-* tokens, light
   and dark) and draws again when the theme, the box's width or its data change (a soft tab change or a quiet
   refresh replaces the page's HTML). */
(function () {
  "use strict";
  var me = document.currentScript, lib = null;
  var version = (me && me.src.split("?")[1]) || "";

  function load() {
    if (window.echarts) return Promise.resolve(window.echarts);
    if (lib) return lib;
    lib = new Promise(function (ok, ko) {
      var s = document.createElement("script");
      s.src = "/static/vendor/echarts-6.1.0.min.js" + (version ? "?" + version : "");
      s.onload = function () { ok(window.echarts); };
      s.onerror = function () { lib = null; ko(new Error("echarts")); };
      document.head.appendChild(s);
    });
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
      animationDuration: 500, animationDurationUpdate: 300,
      textStyle: { fontFamily: t.font, color: t.muted, fontSize: 11 },
      tooltip: {
        confine: true, backgroundColor: t.surface, borderColor: t.line, borderWidth: 1, padding: [8, 10],
        textStyle: { color: t.ink, fontSize: 12, fontFamily: t.font },
        extraCssText: "border-radius: 12px; box-shadow: 0 6px 24px rgba(0,0,0,.12);"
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
        graphic: [{ type: "text", left: 30, top: 214, style: { text: "entraînement", fill: t.muted, font: "10px " + t.font } }],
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
          renderItem: function (p, api) {
            var a = api.coord([api.value(0), api.value(2)]), b = api.coord([api.value(1), api.value(2)]);
            var h = api.size([0, 1])[1] * 0.62;
            return { type: "rect", shape: { x: a[0], y: a[1] - h / 2, width: Math.max(b[0] - a[0], 1.5), height: h, r: 3 },
                     style: { fill: colour[d.segs[p.dataIndex][3]] || t.sleep } };
          }
        }]
      });
    },

    // Récupération ce matin: each signal in % of the usual (100 %), the 70 threshold
    radar: function (d, t) {
      var top = d.top, ring = function (level) { return d.ind.map(function () { return level; }); };
      return Object.assign(base(t), {
        tooltip: { show: false },
        radar: {
          indicator: d.ind.map(function (i) { return { name: i.name, max: top, min: 0 }; }),
          radius: "58%", center: ["50%", "54%"], axisNameGap: 8, splitNumber: 3, shape: "polygon",
          axisName: { color: t.ink, fontSize: 12, fontWeight: 600, fontFamily: t.font },
          splitLine: { lineStyle: { color: t.line } }, splitArea: { show: false }, axisLine: { lineStyle: { color: t.line } }
        },
        series: [{
          type: "radar", silent: true,
          data: [
            { value: ring(1), name: "habituel", symbol: "none", lineStyle: { color: t.muted, type: "dashed", width: 1.2 } },
            { value: ring(0.7), name: "seuil", symbol: "none", lineStyle: { color: t.warn, type: "dotted", width: 1.2 } },
            { value: d.today.map(function (v) { return v == null ? 0 : v; }), name: "ce matin", symbol: "circle", symbolSize: 7,
              itemStyle: { color: t.ok }, lineStyle: { color: t.ok, width: 2 }, areaStyle: { color: t.c("--pf-state-ok", 0.22) } }
          ]
        }]
      });
    },

    // Sommeil et VFC: one point per night, the usual VFC band
    scatter: function (d, t) {
      var n = d.pts.length;
      return Object.assign(base(t), {
        grid: { left: 36, right: 10, top: 16, bottom: 26 },
        xAxis: { type: "value", interval: 1, min: function (v) { return Math.floor(v.min); }, max: function (v) { return Math.ceil(v.max); },
                 axisLabel: { ...axisText(t), formatter: "{value} h" },
                 splitLine: { show: false }, axisLine: { lineStyle: { color: t.line } } },
        yAxis: { type: "value", scale: true, name: "ms", nameTextStyle: axisText(t), axisLabel: axisText(t),
                 splitLine: { lineStyle: { color: t.line } } },
        tooltip: Object.assign(base(t).tooltip, { trigger: "item", formatter: function (p) { return p.data[2]; } }),
        series: [{
          type: "scatter", data: d.pts.map(function (p, k) {
            return { value: p, symbolSize: k === n - 1 ? 13 : 9,
                     itemStyle: { color: k === n - 1 ? t.ink : t.c("--pf-accent", 0.65) } };
          }),
          markArea: d.band ? { silent: true, itemStyle: { color: t.c("--pf-accent", 0.12) },
                               data: [[{ yAxis: d.band[0] }, { yAxis: d.band[1] }]] } : undefined
        }]
      });
    },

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

    // Calendrier: 12 weeks, a square a day, its shade its minutes
    calendar: function (d, t) {
      var steps = d.steps, shades = [t.soft, t.c("--pf-accent", 0.25), t.c("--pf-accent", 0.5), t.c("--pf-accent", 0.75), t.accent];
      return Object.assign(base(t), {
        tooltip: Object.assign(base(t).tooltip, { trigger: "item", formatter: function (p) { return p.data[2]; } }),
        visualMap: { show: false, type: "piecewise", dimension: 1,
                     pieces: [{ max: steps[0], color: shades[0] }, { gt: steps[0], lte: steps[1], color: shades[1] },
                              { gt: steps[1], lte: steps[2], color: shades[2] }, { gt: steps[2], lte: steps[3], color: shades[3] },
                              { gt: steps[3], color: shades[4] }] },
        calendar: {
          range: d.range, orient: "horizontal", left: 22, right: 4, top: 20, bottom: 4, cellSize: ["auto", "auto"],
          splitLine: { show: false }, itemStyle: { color: "transparent", borderColor: t.surface, borderWidth: 3 },
          dayLabel: { firstDay: 1, nameMap: ["D", "L", "M", "M", "J", "V", "S"], color: t.muted, fontSize: 10, margin: 6 },
          monthLabel: { nameMap: ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."],
                        color: t.muted, fontSize: 10, margin: 6 },
          yearLabel: { show: false }
        },
        series: [{ type: "heatmap", coordinateSystem: "calendar",
                   data: d.days.map(function (x) {
                     return x[0] === d.today ? { value: x, itemStyle: { borderColor: t.ink, borderWidth: 2 } } : x;
                   }),
                   itemStyle: { borderRadius: 4, borderColor: t.surface, borderWidth: 3 } }]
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

  function draw(el, ec) {
    var kind = el.getAttribute("data-ec"), raw = el.getAttribute("data-ec-data");
    if (!build[kind] || !raw) return;
    var key = kind + "|" + raw + "|" + document.documentElement.className + "|" + document.body.className;
    var chart = ec.getInstanceByDom(el);
    if (chart && el.__pfEcKey === key && el.querySelector("svg, canvas")) return;
    if (chart) chart.dispose();
    chart = ec.init(el, null, { renderer: "svg" });
    chart.setOption(build[kind](JSON.parse(raw), tokens()));
    el.__pfEcKey = key;
    if (el.parentNode && el.parentNode.classList.contains("pf-tl-wrap")) {  // the SVG's twin: show the drawing
      el.parentNode.classList.add("has-ec");
      chart.resize();
    }
    if (charts.indexOf(chart) < 0) charts.push(chart);
    if (window.ResizeObserver && !el.__pfEcRo) {
      el.__pfEcRo = new ResizeObserver(function () { var c = ec.getInstanceByDom(el); if (c) c.resize(); });
      el.__pfEcRo.observe(el);
    }
  }

  function scan(root) {
    var boxes = (root || document).querySelectorAll("[data-ec]");
    charts = charts.filter(function (c) { if (c.isDisposed() || !document.contains(c.getDom())) { if (!c.isDisposed()) c.dispose(); return false; } return true; });
    if (!boxes.length) return;
    load().then(function (ec) { for (var i = 0; i < boxes.length; i++) { try { draw(boxes[i], ec); } catch (_) {} } })
          .catch(function () { /* without ECharts, the boxes stay empty: their words are on them */ });
  }

  window.PFCharts = { scan: scan };
  function all() { scan(document); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", all); else all();
  document.addEventListener("pf:tabchange", all);
  document.addEventListener("pf:tabupdated", all);
  document.addEventListener("htmx:afterSettle", all);
  // the theme: a class on <html> or <body>, or the system's
  var mo = new MutationObserver(all);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  if (document.body) mo.observe(document.body, { attributes: true, attributeFilter: ["class"] });
  if (window.matchMedia) {
    var mq = matchMedia("(prefers-color-scheme: dark)");
    if (mq.addEventListener) mq.addEventListener("change", all);
  }
})();
