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
    // 30 jours: sleep, VFC and training on the same days, one touch reads the three
    month: function (d, t) {
      var n = d.labels.length, x = [], i;
      for (i = 0; i < n; i++) x.push(d.ticks[i]);
      var hrvDots = d.hrv.map(function (v, k) {
        if (v == null) return null;
        var out = d.side[k] === "below" || d.side[k] === "above";
        return { value: v, itemStyle: { color: out ? t.warn : t.ok, borderColor: t.surface, borderWidth: 1.5 },
                 symbolSize: k === n - 1 ? 10 : 7 };
      });
      var band = d.lo.map(function (lo, k) { return lo == null || d.hi[k] == null ? null : d.hi[k] - lo; });
      var vals = d.hrv.concat(d.lo, d.hi).filter(function (v) { return v != null; });
      var lo = Math.floor(Math.min.apply(null, vals) / 10) * 10, hi = Math.ceil(Math.max.apply(null, vals) / 10) * 10;
      if (hi - lo < 20) { lo -= 5; hi += 5; }
      var grids = [{ top: 22, height: 82 }, { top: 132, height: 92 }, { top: 252, height: 70 }];
      var xs = grids.map(function (g, k) {
        return { type: "category", gridIndex: k, data: x, boundaryGap: true,
                 axisLine: { show: k === 2, lineStyle: { color: t.line } }, axisTick: { show: false },
                 axisLabel: k === 2 ? { ...axisText(t), interval: function (j) { return (n - 1 - j) % 7 === 0; } } : { show: false } };
      });
      var ys = [
        { gridIndex: 0, min: 0, max: function (v) { return Math.max(10, Math.ceil(v.max)); }, interval: 4,
          axisLabel: { ...axisText(t), formatter: "{value} h" }, splitLine: { lineStyle: { color: t.line } } },
        { gridIndex: 1, min: lo, max: hi, interval: (hi - lo) / 2, axisLabel: axisText(t), splitLine: { lineStyle: { color: t.line } } },
        { gridIndex: 2, min: 0, max: function (v) { return Math.max(60, Math.ceil(v.max / 30) * 30); }, splitNumber: 2,
          axisLabel: { ...axisText(t), formatter: function (v) { return v ? hm(v / 60) : "0"; } }, splitLine: { lineStyle: { color: t.line } } }
      ];
      var title = function (text, top) {
        return { type: "text", left: 0, top: top, style: { text: text, fill: t.ink, font: "600 12px " + t.font } };
      };
      return Object.assign(base(t), {
        grid: grids.map(function (g) { return { left: 38, right: 8, top: g.top, height: g.height }; }),
        xAxis: xs, yAxis: ys,
        axisPointer: { link: [{ xAxisIndex: "all" }], lineStyle: { color: t.muted, type: "dashed" } },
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
        graphic: [title("Sommeil", 2), title("VFC", 112), title("Entraînement", 232)],
        series: [
          { type: "bar", xAxisIndex: 0, yAxisIndex: 0, data: d.sleep, barWidth: "62%",
            itemStyle: { color: t.sleep, borderRadius: [3, 3, 0, 0] },
            markLine: { silent: true, symbol: "none", label: { show: false },
                        lineStyle: { color: t.c("--pf-tone-long", 0.6), type: "dashed" }, data: [{ yAxis: 8 }] } },
          { type: "line", xAxisIndex: 1, yAxisIndex: 1, data: d.lo, stack: "band", symbol: "none", silent: true,
            lineStyle: { opacity: 0 }, tooltip: { show: false }, connectNulls: false },
          { type: "line", xAxisIndex: 1, yAxisIndex: 1, data: band, stack: "band", symbol: "none", silent: true,
            lineStyle: { opacity: 0 }, areaStyle: { color: t.c("--pf-accent", 0.14) }, tooltip: { show: false } },
          { type: "line", xAxisIndex: 1, yAxisIndex: 1, data: hrvDots, connectNulls: true, showSymbol: true, showAllSymbol: true,
            symbol: "circle", lineStyle: { color: t.c("--pf-ink", 0.22), width: 1 } },
          { type: "bar", xAxisIndex: 2, yAxisIndex: 2, data: d.load, barWidth: "62%",
            itemStyle: { color: t.race, borderRadius: [3, 3, 0, 0] } }
        ]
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
