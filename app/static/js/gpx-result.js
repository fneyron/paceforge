// The race plan page (partials/gpx_result.html): the profile, the map, the passages, the objective, the sheets.
// A static file (cached a year under ?v=<its own hash>, app/assets.py), not an inline script: the plan page itself is never cached, and
// a strict content security policy runs no inline code. What the page needs from the server comes from the partial:
// #simulator-root's data-* attributes and its JSON blocks (#plan-waypoints, #plan-weather, #plan-live). The partial
// arrives with the page, or later, swapped in by htmx: each #simulator-root is set up once (pfPlan.boot: at once when
// the document is parsed, on htmx:afterSettle, and when this file runs again), the previous one's listeners removed.
(function () {
    if (window.pfPlan) { window.pfPlan.boot(); return; }
    function boot() {
        var root = document.getElementById('simulator-root');
        if (!root || root.pfPlanReady) return;
        root.pfPlanReady = true;
        if (window._sim && window._sim._cleanup) { try { window._sim._cleanup(); } catch (e) {} }
        window._sim = {};
        initPlan(root);
    }
    window.pfPlan = { boot: boot };
    function readJson(root, id) { var el = root.querySelector('#' + id); if (!el) return null; try { return JSON.parse(el.textContent); } catch (e) { return null; } }

function initPlan(root) {
    var ds = root.dataset;
    // the plan's listeners on document and window go with it (cleanup, before another plan is set up)
    var listeners = window.AbortController ? new AbortController() : null;
    function listen(target, type, fn, capture) { target.addEventListener(type, fn, listeners ? { capture: !!capture, signal: listeners.signal } : !!capture); }
    var isDark = document.documentElement.classList.contains('dark');
    var course = JSON.parse(document.getElementById('courseJsonData').value);
    var routeCoords = course.route_coords || [];
    var elevData = course.elevation_points || [];
    var totalDistKm = course.total_distance_km || 0;
    var predictedTotalS = parseInt(ds.estS, 10) || 0;  // « Estimation »: the finish, its stops in it (not the course's moving time)
    var objectiveSet = ds.objectiveSet === '1';  // a time he set (typed, slid): his until « Revenir à l'estimation »

    var map = null, hoverMarker = null, gone = false;
    var checkpoints = [], cpMarkerEls = [];
    var currentHeatFactor = 1.0, currentHourly = null, currentWeather = null;
    var savedSportType = ds.sport || 'trail';
    var currentRouteId = ds.routeId ? parseInt(ds.routeId, 10) : null;
    var liveAnchor = readJson(root, 'plan-live');
    var planData = null;
    var gridC = isDark ? '#333' : '#f0f0f0', mutedC = isDark ? '#6b7280' : '#9ca3af';
    // phone state, re-applied after every table swap
    var openCp = null, focusKm = null;
    // the race's name, date and start as last saved: the fields of « Nom, date et départ » only count once saved
    var raceName = (document.getElementById('save-name') || {}).value || '', raceDate = (document.getElementById('race-date') || {}).value || '', startVal = (document.getElementById('start-time') || {}).value || '06:00';
    function isCompact() { return window.innerWidth < 1024; }

    function fmtHM(s) { var h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60); if (m === 60) { h += 1; m = 0; } return h + 'h' + (m < 10 ? '0' : '') + m; }
    function fmtDur(s) { return s >= 3600 ? fmtHM(s) : Math.round(s / 60) + ' min'; }
    function fmtClock(s) { var r = ((s % 86400) + 86400) % 86400, h = Math.floor(r / 3600), m = Math.floor((r % 3600) / 60); return (h < 10 ? '0' : '') + h + ':' + (m < 10 ? '0' : '') + m; }
    function fmtMargin(s) { var a = Math.abs(s), h = Math.floor(a / 3600), m = Math.floor((a % 3600) / 60); return (s < 0 ? '−' : '+') + h + 'h' + (m < 10 ? '0' : '') + m; }
    function interpElev(km) { return Math.round(elevAt(km)); }
    function findCoordAtKm(km) {
        var n = routeCoords.length; if (!n) return null;
        var lo = 0, hi = n - 1;
        while (hi - lo > 1) { var mid = (lo + hi) >> 1; if (routeCoords[mid][2] <= km) lo = mid; else hi = mid; }
        return (Math.abs(routeCoords[lo][2] - km) <= Math.abs(routeCoords[hi][2] - km)) ? routeCoords[lo] : routeCoords[hi];
    }
    function idxAtKm(km) { var n = routeCoords.length, lo = 0, hi = n - 1; while (hi - lo > 1) { var mid = (lo + hi) >> 1; if (routeCoords[mid][2] <= km) lo = mid; else hi = mid; } return lo; }

    // ── MAP ──
    // MapLibre (800 KB), served from here like every other asset (no CDN runs code in the session), loads only when the map is asked for
    var mapLibLoading = null, MAP_LIB = '/static/vendor/maplibre-gl/maplibre-gl', MAP_JS_V = ds.mapJsV || '0', MAP_CSS_V = ds.mapCssV || '0';
    function loadMapLib(cb) {
        if (window.maplibregl) { cb(); return; }
        if (!mapLibLoading) {
            mapLibLoading = new Promise(function (resolve) {
                var l = document.createElement('link'); l.rel = 'stylesheet'; l.href = MAP_LIB + '.css?v=' + MAP_CSS_V; document.head.appendChild(l);
                var sc = document.createElement('script'); sc.src = MAP_LIB + '.js?v=' + MAP_JS_V; sc.onload = resolve; sc.onerror = resolve; document.head.appendChild(sc);
            });
        }
        mapLibLoading.then(cb);
    }
    // the credits their terms ask for: the styles carry OpenStreetMap's, CARTO's and OpenFreeMap's, the relief source its own;
    // MapLibre's standard control shows them all (the « i » at the bottom right, closed until touched)
    var MAP_CREDIT = '<a href="https://maplibre.org/" target="_blank" rel="noopener">MapLibre</a>';
    var DEM_CREDIT = 'Relief : <a href="https://registry.opendata.aws/terrain-tiles/" target="_blank" rel="noopener">Terrain Tiles</a> (Mapzen, AWS)';
    function closeAttribution(el) { var d = el.querySelector('details.maplibregl-ctrl-attrib'); if (d) { d.removeAttribute('open'); d.classList.remove('maplibregl-compact-show'); } }
    function tok(n, fb) { try { var v = getComputedStyle(document.documentElement).getPropertyValue('--pf-' + n).trim().split(/\s+/); if (v.length === 3) return 'rgb(' + v.join(',') + ')'; } catch (e) {} return fb; }
    var DEM_TILES = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';
    var terrain3d = false, ctl3dBtn = null;
    try { terrain3d = !isCompact() && localStorage.getItem('pf.map3d') === '1'; } catch (e) {}
    function esc(t) { return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
    function routeGradientExpr() {
        // one line, coloured by the same 0.5 km-averaged grade as the profile (no confetti)
        var n = Math.min(400, Math.max(20, Math.floor(totalDistKm * 3))), expr = ['step', ['line-progress']];
        expr.push(slopeColor(gradeAt(totalDistKm / n / 2)));
        for (var k = 1; k < n; k++) { var km = totalDistKm * (k + 0.5) / n; expr.push(k / n, slopeColor(gradeAt(km))); }
        return expr;
    }
    function initMap() {
        if (!routeCoords.length) return;
        var el = document.getElementById('courseMap'); if (!el || !window.maplibregl) return;
        if (map) { try { map.remove(); } catch(e) {} map = null; }
        var coords = routeCoords.map(function(c) { return [c[1], c[0]]; });
        var lons = coords.map(function(c){return c[0];}), lats = coords.map(function(c){return c[1];});
        map = new maplibregl.Map({
            container: el,
            // phones get the lighter style: the outdoor one plus terrain plus contours is too much for Safari's memory
            style: isDark ? 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json' : (isCompact() ? 'https://tiles.openfreemap.org/styles/positron' : 'https://tiles.openfreemap.org/styles/liberty'),
            bounds: [[Math.min.apply(null,lons),Math.min.apply(null,lats)],[Math.max.apply(null,lons),Math.max.apply(null,lats)]],
            // the map is an overlay (full screen on the phone, a modal on desktop): nothing scrolls under it, so no cooperative gestures
            fitBoundsOptions: { padding: 48 }, attributionControl: false, maxPitch: 72, fadeDuration: 0,
            pixelRatio: Math.min(2, window.devicePixelRatio || 1), maxTileCacheSize: isCompact() ? 40 : 120,
        });
        map.addControl(new maplibregl.NavigationControl({ showCompass: true, visualizePitch: true }), 'top-left');
        map.addControl(new maplibregl.AttributionControl({ compact: true, customAttribution: MAP_CREDIT }), 'bottom-right');
        closeAttribution(el);  // MapLibre opens it on its first credits: closed, the « i » is enough
        if (!isCompact()) map.addControl({
            onAdd: function () { var d = document.createElement('div'); d.className = 'maplibregl-ctrl'; var b = document.createElement('button'); b.type = 'button'; b.className = 'map-ctl'; b.textContent = '3D'; b.title = 'Relief en 3D'; b.setAttribute('aria-pressed', terrain3d ? 'true' : 'false'); b.onclick = function () { setTerrain3d(!terrain3d); }; d.appendChild(b); ctl3dBtn = b; return d; },
            onRemove: function () { ctl3dBtn = null; }
        }, 'top-left');
        var hoverEl = document.createElement('div');
        hoverEl.style.cssText = 'width:14px;height:14px;background:' + tok('accent', '#2F6B4F') + ';border:2px solid #fff;border-radius:50%;box-shadow:0 1px 4px rgba(0,0,0,0.3);display:none;';
        hoverMarker = new maplibregl.Marker({ element: hoverEl }).setLngLat([0, 0]).addTo(map);
        map.on('load', function() {
            map.addSource('dem', { type: 'raster-dem', tiles: [DEM_TILES], encoding: 'terrarium', tileSize: 256, maxzoom: 15, attribution: DEM_CREDIT });
            closeAttribution(el);
            var firstSymbol = (map.getStyle().layers || []).filter(function (l) { return l.type === 'symbol'; })[0];
            if (!isCompact()) map.addLayer({ id: 'hillshade', type: 'hillshade', source: 'dem', paint: { 'hillshade-exaggeration': isDark ? 0.25 : 0.32, 'hillshade-shadow-color': '#475569', 'hillshade-highlight-color': '#ffffff', 'hillshade-accent-color': '#94a3b8' } }, firstSymbol ? firstSymbol.id : undefined);
            // contour lines from the same DEM (Komoot / Gaia look), when the plugin is there
            try {
                if (false && window.mlcontour) {  // contour lines: off — too heavy for what they bring
                    var demC = new mlcontour.DemSource({ url: DEM_TILES, encoding: 'terrarium', maxzoom: 13, worker: true });
                    demC.setupMaplibre(maplibregl);
                    map.addSource('contours', { type: 'vector', maxzoom: 15, tiles: [demC.contourProtocolUrl({ multiplier: 1, thresholds: { 10: [200, 1000], 11: [100, 500], 12: [50, 250], 13: [20, 100], 14: [10, 50] }, elevationKey: 'ele', levelKey: 'level', contourLayer: 'contours' })] });
                    map.addLayer({ id: 'contours', type: 'line', source: 'contours', 'source-layer': 'contours', minzoom: 10, filter: ['>', ['to-number', ['get', 'ele'], 0], 0], paint: { 'line-color': isDark ? 'rgba(255,255,255,0.18)' : 'rgba(120,83,48,0.35)', 'line-width': ['match', ['to-number', ['get', 'level'], 0], 1, 0.9, 0.45] } }, firstSymbol ? firstSymbol.id : undefined);
                    map.addLayer({ id: 'contour-labels', type: 'symbol', source: 'contours', 'source-layer': 'contours', minzoom: 12, filter: ['all', ['>', ['to-number', ['get', 'level'], 0], 0], ['>', ['to-number', ['get', 'ele'], 0], 0]], layout: { 'symbol-placement': 'line', 'text-size': 9, 'text-field': ['concat', ['to-string', ['get', 'ele']], ' m'], 'text-font': ['Noto Sans Regular'] }, paint: { 'text-color': isDark ? '#9ca3af' : '#8b6b4a', 'text-halo-color': isDark ? '#111827' : '#ffffff', 'text-halo-width': 1 } });
                }
            } catch (e) { console.warn('contours off', e); }
            map.addSource('route', { type: 'geojson', lineMetrics: true, data: { type: 'Feature', geometry: { type: 'LineString', coordinates: coords }, properties: {} } });
            map.addLayer({ id: 'route-casing', type: 'line', source: 'route', paint: { 'line-color': '#ffffff', 'line-width': 7, 'line-opacity': 0.85 }, layout: { 'line-cap': 'round', 'line-join': 'round' } });
            map.addLayer({ id: 'route', type: 'line', source: 'route', paint: { 'line-width': 4, 'line-gradient': routeGradientExpr() }, layout: { 'line-cap': 'round', 'line-join': 'round' } });
            map.addSource('hi-seg', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
            map.addLayer({ id: 'hi-seg', type: 'line', source: 'hi-seg', paint: { 'line-width': 10, 'line-color': tok('accent', '#2F6B4F'), 'line-opacity': 0.45 }, layout: { 'line-cap': 'round', 'line-join': 'round' } });
            new maplibregl.Marker({ color: '#22c55e', scale: 0.8 }).setLngLat(coords[0]).setPopup(new maplibregl.Popup({ closeButton: false }).setHTML('<b>Départ</b>')).addTo(map);
            new maplibregl.Marker({ color: '#ef4444', scale: 0.8 }).setLngLat(coords[coords.length - 1]).setPopup(new maplibregl.Popup({ closeButton: false }).setHTML('<b>Arrivée</b>')).addTo(map);
            renderCpOnMap();
            if (terrain3d) applyTerrain(true, false);
            if (pendingFly !== null) { var pf = pendingFly; pendingFly = null; flyNow(pf); }
        });
        var mapHoverRaf = null, mapHoverPt = null;
        map.on('mousemove', function(e) {
            mapHoverPt = e.lngLat; if (mapHoverRaf) return;
            mapHoverRaf = requestAnimationFrame(function () {
                mapHoverRaf = null; var best = null, bestD = Infinity, stride = Math.max(1, Math.floor(routeCoords.length / 2500));
                for (var i = 0; i < routeCoords.length; i += stride) { var dx = routeCoords[i][1] - mapHoverPt.lng, dy = routeCoords[i][0] - mapHoverPt.lat, d = dx*dx + dy*dy; if (d < bestD) { bestD = d; best = routeCoords[i]; } }
                if (best && hoverMarker) { hoverMarker.setLngLat([best[1], best[0]]); hoverMarker.getElement().style.display = 'block'; syncChart(best[2]); }
            });
        });
        map.on('mouseout', function() { if (hoverMarker) hoverMarker.getElement().style.display = 'none'; clearChart(); });
        map.on('webglcontextlost', function () { try { el.innerHTML = '<div class="h-full flex items-center justify-center text-xs text-gray-500">Carte interrompue par le navigateur · <button type="button" class="underline ml-1" data-sim="reopenMap">recharger</button></div>'; } catch (e) {} map = null; cpMarkerEls = []; hoverMarker = null; });
    }
    function reopenMap() { if (map) { try { map.remove(); } catch (e) {} map = null; } hoverMarker = null; cpMarkerEls = []; if (mapOpen()) mountMap(); else toggleMap(true); }
    function applyTerrain(on, animate) {
        if (!map || !map.getSource || !map.getSource('dem')) return;
        try {
            if (on) {
                map.setTerrain({ source: 'dem', exaggeration: 1.35 });
                try { if (map.getLayer('hillshade')) map.setLayoutProperty('hillshade', 'visibility', 'none'); } catch (e) {}
                try { map.setSky({ 'sky-color': isDark ? '#0f172a' : '#bfdbfe', 'horizon-color': isDark ? '#1e293b' : '#e0f2fe', 'fog-color': isDark ? '#1e293b' : '#f8fafc', 'sky-horizon-blend': 0.6, 'horizon-fog-blend': 0.6, 'fog-ground-blend': 0.7 }); } catch (e) {}
                map.easeTo({ pitch: 62, bearing: map.getBearing() || -25, duration: animate ? 900 : 0 });
            } else {
                map.setTerrain(null);
                try { if (map.getLayer('hillshade')) map.setLayoutProperty('hillshade', 'visibility', 'visible'); } catch (e) {}
                map.easeTo({ pitch: 0, bearing: 0, duration: animate ? 600 : 0 });
            }
        } catch (e) { console.error('terrain', e); }
        if (ctl3dBtn) ctl3dBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    function setTerrain3d(on) { terrain3d = !!on; try { localStorage.setItem('pf.map3d', on ? '1' : '0'); } catch (e) {} applyTerrain(terrain3d, true); }
    // « Voir sur la carte »: the map opens over the page, centred on the point (once it has loaded)
    var pendingFly = null;
    function flyToCp(i) {
        var cp = checkpoints[i]; if (!cp) return;
        toggleMap(true);
        if (!map || !(map.getSource && map.getSource('route'))) { pendingFly = i; return; }  // loaded() is false while terrain tiles stream in
        flyNow(i);
    }
    function flyNow(i) {
        var cp = checkpoints[i], c = cp ? findCoordAtKm(cp.distance_km) : null; if (!c || !map) return;
        cpMarkerEls.forEach(function (m) { var pp = m.getPopup(); if (pp && pp.isOpen()) m.togglePopup(); });  // one popup at a time
        map.flyTo({ center: [c[1], c[0]], zoom: Math.max(map.getZoom(), 12.5), duration: 900 });
        setTimeout(function () { if (cpMarkerEls[i] && !cpMarkerEls[i].getPopup().isOpen()) cpMarkerEls[i].togglePopup(); }, 950);
    }
    function mapHighlight(startKm, endKm) {
        if (!map || !map.getSource || !map.getSource('hi-seg')) return;
        var feats = [];
        if (startKm !== null && endKm > startKm) {
            var a = idxAtKm(startKm), b = idxAtKm(endKm), step = Math.max(1, Math.floor((b - a) / 300)), line = [];
            for (var i = a; i <= b; i += step) line.push([routeCoords[i][1], routeCoords[i][0]]);
            if (line.length > 1) feats.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: line }, properties: {} });
        }
        map.getSource('hi-seg').setData({ type: 'FeatureCollection', features: feats });
    }
    // the map is never inline: an overlay, full screen on the phone, a centred modal on desktop; always closed on load
    function mapOpen() { var w = document.getElementById('map-wrap'); return !!w && !w.classList.contains('hidden'); }
    var mapOpener = null;  // the chip or « Voir sur la carte » that opened the map: focus goes back to it on close
    function toggleMap(force) {
        var wrap = document.getElementById('map-wrap'); if (!wrap) return;
        var show = (force === undefined) ? wrap.classList.contains('hidden') : !!force;
        if (show && !wrap.classList.contains('hidden')) return;
        if (!show && wrap.classList.contains('hidden')) return;
        if (show) { var ae = document.activeElement; mapOpener = (ae && ae !== document.body && !wrap.contains(ae)) ? ae : null; }
        wrap.classList.toggle('hidden', !show);
        document.body.style.overflow = show ? 'hidden' : '';
        if (!show) {
            pendingFly = null;
            if (isCompact() && map) { try { map.remove(); } catch (e) {} map = null; hoverMarker = null; cpMarkerEls = []; }
            var op = mapOpener; mapOpener = null;
            if (op && document.contains(op) && op.offsetParent !== null) { try { op.focus({ preventScroll: true }); } catch (e) {} }
            return;
        }
        setTimeout(function () { var x = wrap.querySelector('.pf-mapov-x'); if (x) { try { x.focus({ preventScroll: true }); } catch (e) {} } }, 30);
        if (!map) {
            if (!window.maplibregl) { loadMapLib(function () { if (window.maplibregl) mountMap(); else document.getElementById('courseMap').innerHTML = '<div class="h-full flex items-center justify-center text-xs text-gray-400">Carte indisponible (script non chargé)</div>'; }); return; }
            mountMap();
        } else {
            // closed, the map fell back to a default-size canvas: size it to the panel now, before any flyTo centres on a point
            try { map.resize(); } catch (e) {}
        }
    }
    // the open map keeps the keyboard: Tab cycles inside the panel
    function trapMapTab(ev) {
        var panel = document.querySelector('#map-wrap .pf-mapov-panel'); if (!panel) return;
        var f = Array.prototype.filter.call(panel.querySelectorAll('button, [href], input, select, [tabindex]:not([tabindex="-1"])'), function (el) { return !el.disabled && el.offsetParent !== null; });
        if (!f.length) return;
        var first = f[0], last = f[f.length - 1], ae = document.activeElement;
        if (!panel.contains(ae)) { ev.preventDefault(); first.focus(); }
        else if (ev.shiftKey && ae === first) { ev.preventDefault(); last.focus(); }
        else if (!ev.shiftKey && ae === last) { ev.preventDefault(); first.focus(); }
    }
    // the map is built once its script is here and the panel is still open
    function mountMap() {
        var wrap = document.getElementById('map-wrap'); if (map || !wrap || wrap.classList.contains('hidden')) return;
        try { initMap(); } catch (e) { console.error('map init failed (WebGL?)', e); }
        if (!map) document.getElementById('courseMap').innerHTML = '<div class="h-full flex items-center justify-center text-xs text-gray-400">Carte indisponible dans ce navigateur</div>';
    }

    // ── PROFILE: the band — night, numbered pins, switch line, autonomy brackets ──
    // slope classes shared by the map line, the profile ground and the legend
    // warm = up (yellow → orange → red → dark red), green = flat, blue = down (darker = steeper)
    var SLOPE_CLASSES = [[15, '#991b1b'], [10, '#ef4444'], [6, '#f97316'], [3, '#facc15'], [-3, '#22c55e'], [-8, '#60a5fa'], [-Infinity, '#2563eb']];
    function slopeColor(pct) { for (var i = 0; i < SLOPE_CLASSES.length; i++) if (pct > SLOPE_CLASSES[i][0]) return SLOPE_CLASSES[i][1]; return SLOPE_CLASSES[SLOPE_CLASSES.length - 1][1]; }
    var SVGNS = 'http://www.w3.org/2000/svg';
    var prof = { svg: null, w: 0, h: 0, compact: false, padL: 46, padR: 12, padT: 34, padB: 34, minE: 0, maxE: 1, twoRows: false, cross: null, dot: null, lbl: null, lblBox: null, lblText: null, cpLayer: null, nightLayer: null, autoLayer: null, switchLayer: null, hiLayer: null, ro: null };
    function mk(tag, attrs) { var el = document.createElementNS(SVGNS, tag); for (var k in attrs) el.setAttribute(k, attrs[k]); return el; }
    function xOf(km) { return prof.padL + (km / (totalDistKm || 1)) * (prof.w - prof.padL - prof.padR); }
    function yOf(e) { return prof.padT + (1 - (e - prof.minE) / ((prof.maxE - prof.minE) || 1)) * (prof.h - prof.padT - prof.padB); }
    function kmOfX(px) { return Math.max(0, Math.min(totalDistKm, (px - prof.padL) / (prof.w - prof.padL - prof.padR) * totalDistKm)); }
    function elevAt(km) {
        var lo = 0, hi = elevData.length - 1; if (hi < 0) return 0;
        if (km <= elevData[0].distance_km) return elevData[0].elevation;
        if (km >= elevData[hi].distance_km) return elevData[hi].elevation;
        while (hi - lo > 1) { var mid = (lo + hi) >> 1; if (elevData[mid].distance_km <= km) lo = mid; else hi = mid; }
        var p = elevData[lo], n = elevData[hi], t = (km - p.distance_km) / ((n.distance_km - p.distance_km) || 1);
        return p.elevation + t * (n.elevation - p.elevation);
    }
    function gradeAt(km) { var d = 0.25; var a = elevAt(Math.max(0, km - d)), b = elevAt(Math.min(totalDistKm, km + d)); var run = Math.min(totalDistKm, km + d) - Math.max(0, km - d); return run > 0 ? (b - a) / (run * 1000) * 100 : 0; }
    function fmtKm(km) { return km.toFixed(1).replace('.', ','); }
    function fmtM(m) { return Math.round(m).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ' '); }
    // pins: one row, or two alternated rows when neighbours are closer than 20 px
    function pinLayout() {
        var compact = prof.w < 640, xs = checkpoints.map(function (cp) { return xOf(cp.distance_km); }), rows = [], small = [], two = false;
        for (var i = 0; i < xs.length; i++) {
            var gap = i > 0 ? xs[i] - xs[i - 1] : Infinity;
            var lim = compact ? 16 : 20;
            rows.push(gap < lim ? 1 - rows[i - 1] : 0); small.push(false);
            if (gap < lim) two = true;
        }
        return { xs: xs, rows: rows, small: small, two: two };
    }

    function initChart() {
        var el = document.getElementById('elevChart');
        if (!el || !elevData.length || !el.clientWidth) return;
        el.innerHTML = '';
        var w = el.clientWidth || 800, h = el.clientHeight || 200, compact = w < 640;
        // no altitude axis, no gridlines: the line, the night, the points. A ~34 px band on top holds the night label and the Carte chip
        // flush left with the title and the rows (no point sits at km 0); the right pad keeps the finish dot whole
        prof.w = w; prof.h = h; prof.compact = compact; prof.padL = 0; prof.padR = compact ? 6 : 8;
        prof.twoRows = false; prof.padT = 34; prof.padB = compact ? 20 : 22;
        var minE = Infinity, maxE = -Infinity;
        for (var i = 0; i < elevData.length; i++) { var e = elevData[i].elevation; if (e < minE) minE = e; if (e > maxE) maxE = e; }
        var range = Math.max(1, maxE - minE), pad = Math.max(20, range * 0.06);
        prof.minE = Math.floor((minE - pad) / 50) * 50; if (minE >= 0) prof.minE = Math.max(0, prof.minE);
        prof.maxE = Math.ceil((maxE + pad) / 50) * 50;
        var base = h - prof.padB;
        // named as one image: the distance, the climb and the high point (the passages below give the detail)
        var svg = mk('svg', { width: w, height: h, viewBox: '0 0 ' + w + ' ' + h, role: 'img',
            'aria-label': 'Profil d’altitude : ' + fmtKm(totalDistKm).replace(/,0$/, '') + ' km, ' + fmtM(course.total_elevation_gain || 0) + ' m de dénivelé positif, point culminant ' + fmtM(maxE) + ' m' });
        svg.style.display = 'block'; svg.style.cursor = 'crosshair'; svg.style.touchAction = 'pan-y'; svg.style.userSelect = 'none';
        // sparse km labels: 0 · 50 · 100 · total on the phone, every 25 km and the total on desktop
        var stepKm = compact ? (totalDistKm > 120 ? 50 : totalDistKm > 50 ? 20 : totalDistKm > 20 ? 10 : 5) : (totalDistKm > 120 ? 25 : totalDistKm > 50 ? 10 : totalDistKm > 20 ? 5 : 2);
        var axis = mk('g', {}), totX = xOf(totalDistKm);
        var axLabel = function (x, text, anchor) { var t = mk('text', { x: x, y: base + 14, 'text-anchor': anchor, 'class': 'pfp-ax' }); t.textContent = text; axis.appendChild(t); };
        axLabel(prof.padL, '0', 'start');
        for (var k = stepKm; k < totalDistKm; k += stepKm) { if (totX - xOf(k) < 56) break; axLabel(xOf(k), String(k), 'middle'); }
        axLabel(totX, fmtKm(totalDistKm).replace(/,0$/, '') + ' km', 'end');  // the same distance as the meta line: 145,6 km
        svg.appendChild(axis);
        var step = Math.max(1, Math.floor(elevData.length / 400)), pts = [];
        for (i = 0; i < elevData.length; i += step) pts.push(elevData[i]);
        if (pts[pts.length - 1] !== elevData[elevData.length - 1]) pts.push(elevData[elevData.length - 1]);
        var d = '';
        pts.forEach(function (p, i) { d += (i ? 'L' : 'M') + xOf(p.distance_km).toFixed(1) + ' ' + yOf(p.elevation).toFixed(1) + ' '; });
        // the A profile: night bands behind, the ground as a soft accent gradient, a 2 px accent line
        var defs = mk('defs', {}), gid = 'pfg-' + Math.random().toString(36).slice(2, 7);
        var fade = mk('linearGradient', { id: gid, x1: 0, x2: 0, y1: 0, y2: 1 });
        fade.appendChild(mk('stop', { offset: '0%', 'class': 'pfp-g0' })); fade.appendChild(mk('stop', { offset: '100%', 'class': 'pfp-g1' }));
        defs.appendChild(fade); svg.appendChild(defs);
        prof.nightLayer = mk('g', {}); svg.appendChild(prof.nightLayer);
        var groundD = d + 'L' + xOf(pts[pts.length - 1].distance_km).toFixed(1) + ' ' + base + ' L' + xOf(pts[0].distance_km).toFixed(1) + ' ' + base + ' Z';
        svg.appendChild(mk('path', { d: groundD, fill: 'url(#' + gid + ')' }));
        svg.appendChild(mk('line', { x1: prof.padL, x2: w - prof.padR, y1: base, y2: base, 'class': 'pfp-base' }));
        svg.appendChild(mk('path', { d: d, 'class': 'pfp-line' }));
        prof.hiLayer = mk('g', {}); svg.appendChild(prof.hiLayer);
        prof.autoLayer = mk('g', {}); svg.appendChild(prof.autoLayer);
        prof.switchLayer = mk('g', {}); svg.appendChild(prof.switchLayer);
        prof.cpLayer = mk('g', {}); svg.appendChild(prof.cpLayer);
        prof.cross = mk('line', { x1: 0, x2: 0, y1: prof.padT, y2: base, 'class': 'pfp-cross', visibility: 'hidden', 'pointer-events': 'none', 'shape-rendering': 'crispEdges' });
        prof.dot = mk('circle', { r: 4, 'class': 'pfp-hdot', visibility: 'hidden', 'pointer-events': 'none' });
        var lbl = mk('g', { visibility: 'hidden', 'pointer-events': 'none' });
        prof.lblBox = mk('rect', { rx: 6, ry: 6, height: 18, 'class': 'pfp-lblbox' });
        prof.lblText = mk('text', { 'class': 'pfp-lbltext', y: 12.5 });
        lbl.appendChild(prof.lblBox); lbl.appendChild(prof.lblText); prof.lbl = lbl;
        svg.appendChild(prof.cross); svg.appendChild(prof.dot); svg.appendChild(lbl);

        // pointer: hover = crosshair, pin = drag (touch: hold 200 ms), click on the area = new point
        var drag = null, press = null, holdTimer = null, touchHideT = null;
        function kmFromEvent(ev) { var r = svg.getBoundingClientRect(); return kmOfX((ev.clientX - r.left) * (w / r.width)); }
        function endHold() { if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; } }
        svg.addEventListener('pointerdown', function (ev) {
            var leg = ev.target.closest && ev.target.closest('[data-leg]');
            if (leg && leg._leg && ev.pointerType === 'touch') { press = null; showLeg(leg._leg); return; }
            var g = ev.target.closest && ev.target.closest('[data-cp]');
            if (g) {
                var i = parseInt(g.getAttribute('data-cp'), 10);
                if (ev.pointerType === 'touch') {
                    press = { i: i, x: ev.clientX, y: ev.clientY, id: ev.pointerId };
                    holdTimer = setTimeout(function () { holdTimer = null; if (!press) return; drag = { i: press.i, moved: false }; try { svg.setPointerCapture(press.id); } catch (e) {} press = null; }, 200);
                } else { drag = { i: i, moved: false }; try { svg.setPointerCapture(ev.pointerId); } catch (e) {} ev.preventDefault(); }
                return;
            }
            press = { i: null, x: ev.clientX, y: ev.clientY, touch: ev.pointerType === 'touch' };
            if (ev.pointerType === 'touch') scheduleHover(kmFromEvent(ev), true);
        });
        svg.addEventListener('pointermove', function (ev) {
            var km = kmFromEvent(ev);
            if (drag) { drag.moved = true; drag.km = Math.max(0.1, Math.min(totalDistKm - 0.1, km)); moveCpFlag(drag.i, drag.km); showCross(drag.km); return; }
            if (press && press.i !== null && holdTimer && (Math.abs(ev.clientX - press.x) > 6 || Math.abs(ev.clientY - press.y) > 6)) { endHold(); press = null; return; }
            if (ev.pointerType !== 'touch') { scheduleHover(km, true); return; }
            if (press && press.i === null) { press.scrub = true; scheduleHover(km, true); }
        });
        svg.addEventListener('pointerup', function (ev) {
            endHold();
            if (drag) {
                var dg = drag; drag = null; press = null;
                if (dg.moved && dg.km !== undefined) editCheckpointKm(dg.i, dg.km);
                else { openDetail(dg.i, true); }
                if (!dg.moved && map && checkpoints[dg.i] && mapOpen()) { var c = findCoordAtKm(checkpoints[dg.i].distance_km); if (c) map.flyTo({ center: [c[1], c[0]], zoom: 13 }); if (cpMarkerEls[dg.i]) cpMarkerEls[dg.i].togglePopup(); }
                return;
            }
            // a quick tap on a point (touch): open its row; holding it first starts a drag (above)
            if (press && press.i !== null && press.i !== undefined) { var pi = press.i; press = null; hideCross(); openDetail(pi, true); return; }
            if (press && press.touch) { var pz = press; press = null; if (touchHideT) clearTimeout(touchHideT); touchHideT = setTimeout(function () { hideCross(); highlightRow(null); if (hoverMarker) hoverMarker.getElement().style.display = 'none'; }, pz.scrub ? 2500 : 4000); return; }
            press = null;
        });
        svg.addEventListener('dblclick', function (ev) { if (ev.target.closest && ev.target.closest('[data-cp]')) return; addAtKm(kmFromEvent(ev)); });
        svg.addEventListener('touchmove', function (ev) { if (drag) ev.preventDefault(); }, { passive: false });  // iOS ignores touch-action on svg children
        svg.addEventListener('pointercancel', function () { endHold(); drag = null; press = null; });
        svg.addEventListener('pointerleave', function (ev) { if (ev.pointerType === 'touch' || drag) return; hideCross(); if (hoverMarker) hoverMarker.getElement().style.display = 'none'; highlightRow(null); });
        el.appendChild(svg); prof.svg = svg;
        drawOverlays();
        if (prof.ro) { try { prof.ro.disconnect(); } catch (e) {} }
        if (window.ResizeObserver) { var rt = null; prof.ro = new ResizeObserver(function () { if (rt) clearTimeout(rt); rt = setTimeout(function () { if (el.clientWidth && Math.abs(el.clientWidth - prof.w) > 4) initChart(); }, 120); }); prof.ro.observe(el); }
    }
    function placeLabel(text, cx, y) {
        prof.lblText.textContent = text;
        var tw = prof.lblText.getComputedTextLength() + 12;
        var lx = Math.max(prof.padL, Math.min(prof.w - prof.padR - tw, cx));
        prof.lblBox.setAttribute('width', tw); prof.lblText.setAttribute('x', 6);
        prof.lbl.setAttribute('transform', 'translate(' + lx.toFixed(1) + ',' + y + ')');
        prof.lbl.setAttribute('visibility', 'visible');
    }
    function showCross(km) {
        if (!prof.svg) return;
        var x = xOf(km), y = yOf(elevAt(km));
        prof.cross.setAttribute('x1', x); prof.cross.setAttribute('x2', x); prof.cross.setAttribute('visibility', 'visible');
        prof.dot.setAttribute('cx', x); prof.dot.setAttribute('cy', y); prof.dot.setAttribute('visibility', 'visible');
        var clk = planData ? clockAtKm(km, true) : null;
        var text = 'km ' + fmtKm(km) + ' · ' + fmtM(elevAt(km)) + ' m' + (clk !== null ? ' · ' + fmtClock(clk) : '');
        // label right of the cursor, flipped left near the edge (width estimated: no layout read per frame)
        var tw = text.length * 5.6 + 12, lx = x + 8; if (lx + tw > prof.w - prof.padR) lx = x - 8 - tw;
        placeLabel(text, lx, prof.padT + 2);
    }
    function showSectionLabel(a, b, gain, loss, sec) {
        if (!prof.svg) return;
        var climb = [+gain > 0 ? '+' + gain : '', +loss > 0 ? '−' + loss : ''].filter(Boolean).join('/');  // no « −0 »
        placeLabel(fmtKm(b - a) + ' km' + (climb ? ' · ' + climb : '') + ' · ' + fmtDur(sec), (xOf(a) + xOf(b)) / 2 - 40, prof.padT + 2);
    }
    function hideCross() { if (!prof.svg) return; prof.cross.setAttribute('visibility', 'hidden'); prof.dot.setAttribute('visibility', 'hidden'); prof.lbl.setAttribute('visibility', 'hidden'); }
    var hoverRaf = null, hoverKm = 0, hoverFromChart = false;
    function scheduleHover(km, fromChart) {
        hoverKm = km; hoverFromChart = fromChart; if (hoverRaf) return;
        hoverRaf = requestAnimationFrame(function () {
            hoverRaf = null; showCross(hoverKm); highlightRow(hoverKm);
            if (hoverFromChart && hoverMarker) { var c = findCoordAtKm(hoverKm); if (c) { hoverMarker.setLngLat([c[1], c[0]]); hoverMarker.getElement().style.display = 'block'; } }
        });
    }
    function syncChart(km) { scheduleHover(km, false); }
    function clearChart() { hideCross(); highlightRow(null); }
    function legLabel(l) { return fmtKm(l.km) + ' km' + (l.time_s ? ' · ' + fmtDur(l.time_s) : '') + ' sans ravito'; }
    // phone: no room for a label under the axis, a tap on the bracket shows it for a moment
    var legTimer = null;
    function showLeg(l) {
        if (!prof.svg) return;
        highlightSection(l.start_km, l.end_km);
        placeLabel(legLabel(l) + ' · ' + l.from_name + ' → ' + l.to_name, (xOf(l.start_km) + xOf(l.end_km)) / 2 - 80, prof.padT + 2);
        if (legTimer) clearTimeout(legTimer);
        legTimer = setTimeout(function () { legTimer = null; hideCross(); highlightSection(null, null); }, 3000);
    }
    // the plan shown: Cible, or Optimiste / Sécurité (same shape, the elapsed time scaled, stops included)
    function effScn() { return 'target'; }  // the list shows the three plans side by side; the profile follows Cible
    function shownClock(p) {
        if (!p || p.clock_s === null || p.clock_s === undefined) return null;
        var sc = planData && planData.scenarios, eff = effScn();
        if (!sc || eff === 'target' || p.cum_s === null || p.cum_s === undefined) return p.clock_s;
        var f = eff === 'fast' ? 1 - sc.fast_pct / 100 : 1 + sc.safe_pct / 100;
        return Math.round(planData.start_offset_s + (p.cum_s + (p.stops_s || 0)) * f);
    }
    // clock at any km, linear between points: of the plan shown (shown = true) or of Cible (the night bands are Cible's)
    function clockAtKm(km, shown) {
        if (!planData || !planData.points.length) return null;
        var prevKm = 0, prevC = planData.start_offset_s;
        for (var i = 0; i < planData.points.length; i++) { var p = planData.points[i], c = shown ? shownClock(p) : p.clock_s; if (c === null) continue; if (p.km >= km) { var span = p.km - prevKm; return span > 0 ? prevC + (km - prevKm) / span * (c - prevC) : c; } prevKm = p.km; prevC = c; }
        return prevC;
    }
    function drawOverlays() {
        if (!prof.svg) return;
        var lay = pinLayout();
        var base = prof.h - prof.padB;
        [prof.nightLayer, prof.autoLayer, prof.switchLayer, prof.cpLayer].forEach(function (l) { while (l.firstChild) l.removeChild(l.firstChild); });
        if (planData) {
            // night: a soft band behind the ground, up into the top band where its label sits (left), clear of the Carte chip (right).
            // A band that starts under the chip (a night at the end of the race) carries its label inside, just under the top band: never unlabelled.
            var chipX = prof.w - 96;
            planData.night.forEach(function (b) {
                var x0 = xOf(b.start_km), x1 = xOf(b.end_km), bw = x1 - x0;
                prof.nightLayer.appendChild(mk('rect', { x: x0, y: 0, width: Math.max(1, bw), height: base, 'class': 'pfp-night' }));
                var c0 = clockAtKm(b.start_km), c1 = clockAtKm(b.end_km), full = (c0 !== null && c1 !== null) ? (b.start_km <= 0.05 ? 'Nuit jusqu\'à ' + fmtClock(c1) : 'Nuit · ' + fmtClock(c0) + ' → ' + fmtClock(c1)) : 'Nuit';  // from the start: its clock is in the meta line
                var room = Math.min(x1, chipX) - x0 - 10, t;
                if (room >= 34) { t = mk('text', { x: x0 + 7, y: 21, 'text-anchor': 'start', 'class': 'pfp-nightlbl' }); t.textContent = room >= 120 ? full : 'Nuit'; }
                else {
                    var inner = bw - 12, txt = inner >= 120 ? full : 'Nuit';
                    // narrow band: right-aligned on its end, spilling left if it must
                    t = inner >= 26 ? mk('text', { x: x0 + 6, y: prof.padT + 12, 'text-anchor': 'start', 'class': 'pfp-nightlbl pfp-nightin' }) : mk('text', { x: x1 - 4, y: prof.padT + 12, 'text-anchor': 'end', 'class': 'pfp-nightlbl pfp-nightin' });
                    t.textContent = txt;
                }
                prof.nightLayer.appendChild(t);
            });
        }
        // the open point: a dotted line down to the axis and a soft ring
        if (openCp !== null && openCp >= 0 && checkpoints[openCp]) {
            var ox = xOf(checkpoints[openCp].distance_km), oy = yOf(elevAt(checkpoints[openCp].distance_km));
            prof.switchLayer.appendChild(mk('line', { x1: ox, x2: ox, y1: prof.padT - 6, y2: base, 'class': 'pfp-selline' }));
            prof.switchLayer.appendChild(mk('circle', { cx: ox, cy: oy, r: prof.compact ? 9 : 11, 'class': 'pfp-selring' }));
        }
        // the points sit on the line: one dot style, red when past its cutoff
        checkpoints.forEach(function (cp, i) {
            var x = lay.xs[i], y = yOf(elevAt(cp.distance_km)), pt = planData ? planData.points.filter(function (p) { return p.cp_index === i; })[0] : null;
            var late = pt && pt.cutoff_margin_s !== null && pt.cutoff_margin_s !== undefined && pt.cutoff_margin_s < 0;
            var g = mk('g', { 'data-cp': i, style: 'cursor:grab' });
            g.appendChild(mk('circle', { cx: x, cy: y, r: prof.compact ? 3.8 : 4.4, 'class': late ? 'pfp-late' : 'pfp-cp' }));
            var tt = mk('title', {}), clk = shownClock(pt);
            tt.textContent = cp.name + ' · km ' + fmtKm(cp.distance_km) + (clk !== null ? ' · ' + fmtClock(clk) : '');
            g.appendChild(tt);
            g.appendChild(mk('rect', { x: x - 14, y: y - 14, width: 28, height: 28, fill: 'transparent', style: 'touch-action:none' }));
            prof.cpLayer.appendChild(g);
        });
        var fx = xOf(totalDistKm), fy = yOf(elevAt(totalDistKm));
        prof.cpLayer.appendChild(mk('circle', { cx: fx, cy: fy, r: prof.compact ? 3.8 : 4.4, 'class': 'pfp-fin', 'pointer-events': 'none' }));
    }
    function moveCpFlag(i, km) { var g = prof.cpLayer && prof.cpLayer.querySelector('[data-cp="' + i + '"]'); if (!g) return; var x = xOf(km), old = xOf(checkpoints[i].distance_km), dy = yOf(elevAt(km)) - yOf(elevAt(checkpoints[i].distance_km)); g.setAttribute('transform', 'translate(' + (x - old).toFixed(1) + ',' + dy.toFixed(1) + ')'); }
    function highlightSection(startKm, endKm) {
        if (prof.hiLayer) { while (prof.hiLayer.firstChild) prof.hiLayer.removeChild(prof.hiLayer.firstChild); if (startKm !== null) prof.hiLayer.appendChild(mk('rect', { x: xOf(startKm), y: prof.padT - 6, width: Math.max(2, xOf(endKm) - xOf(startKm)), height: prof.h - prof.padB - prof.padT + 6, 'class': 'pfp-hi', 'pointer-events': 'none' })); }
        mapHighlight(startKm, endKm);
    }
    var hiRow = null;
    var rowRanges = [];
    function cacheRows() { rowRanges = []; document.querySelectorAll('#plan-table [data-row]').forEach(function (r) { rowRanges.push([parseFloat(r.getAttribute('data-start-km')), parseFloat(r.getAttribute('data-end-km')), r]); }); }
    function highlightRow(km) {
        var target = null;
        if (km !== null) for (var ri = 0; ri < rowRanges.length; ri++) { if (km > rowRanges[ri][0] && km <= rowRanges[ri][1]) { target = rowRanges[ri][2]; break; } }
        if (target === hiRow) return;
        if (hiRow) hiRow.classList.remove('is-hi');
        hiRow = target; if (hiRow) hiRow.classList.add('is-hi');
    }
    function bindRows() {
        cacheRows();
        document.querySelectorAll('#plan-table [data-row]').forEach(function (r) {
            if (r._pfBound) return; r._pfBound = true;  // idiomorph keeps the rows: bind once, read the attributes live
            r.addEventListener('mouseenter', function () { if (isCompact()) return; var a = parseFloat(r.getAttribute('data-start-km')), b = parseFloat(r.getAttribute('data-end-km')); if (b > a) { highlightSection(a, b); showSectionLabel(a, b, r.getAttribute('data-gain') || 0, r.getAttribute('data-loss') || 0, parseFloat(r.getAttribute('data-sec')) || 0); } });
            r.addEventListener('mouseleave', function () { if (isCompact()) return; highlightSection(null, null); hideCross(); });
        });
    }

    // ── CHECKPOINTS ──
    function pushCheckpoint(n, km) { if (!n || isNaN(km) || km <= 0 || km >= totalDistKm) return; checkpoints.push({ name: n, distance_km: Math.round(km * 10) / 10, elevation: interpElev(km), kind: 'none', crew: false, drop_bag: false, cutoff_clock: null, target_s: null }); checkpoints.sort(function(a, b) { return a.distance_km - b.distance_km; }); refresh(); recalc(); scheduleSave(); }
    function addCheckpoint() { var n = document.getElementById('cp-name').value.trim(), km = parseFloat(document.getElementById('cp-km').value); document.getElementById('cp-name').value = ''; document.getElementById('cp-km').value = ''; pushCheckpoint(n, km); }
    function addAtKm(km) { km = Math.round(km * 10) / 10; if (km <= 0 || km >= totalDistKm) return; focusKm = km; pushCheckpoint('Point', km); }
    function focusNewRow() {
        if (focusKm === null) return; var km = focusKm, idx = -1; focusKm = null;
        checkpoints.forEach(function (cp, i) { if (Math.abs(cp.distance_km - km) < 0.05) idx = i; }); if (idx < 0) return;
        openSheet(idx); setTimeout(function () { var inp = document.querySelector('#cp-sheet [data-sheet-panel] input[type=text]'); if (inp) { try { inp.focus(); inp.select(); } catch (e) {} } }, 30);
    }
    function anchorOn(cp) { return liveAnchor && cp && Math.abs(parseFloat(liveAnchor.anchor_km) - cp.distance_km) < 0.15; }
    function removeCheckpoint(i) { if (!checkpoints[i]) return; if (anchorOn(checkpoints[i])) { liveAnchor = null; persistLive(); } checkpoints.splice(i, 1); if (openCp === i) openCp = null; else if (openCp !== null && openCp > i) openCp -= 1; if (sheetCp === i) closeSheet(); else if (sheetCp !== null && sheetCp > i) sheetCp -= 1; refresh(); recalc(); scheduleSave(); }
    function confirmRemove(btn, i) {
        if (btn.getAttribute('data-armed')) { removeCheckpoint(i); return; }
        // the point dialog's « Supprimer ce point »: a second tap within 1,5 s deletes
        var html = btn.innerHTML, cls = btn.className;
        btn.setAttribute('data-armed', '1'); btn.innerHTML = 'Supprimer ?';
        btn.className = cls + ' border-red-300 text-danger font-semibold';
        setTimeout(function () { if (btn.getAttribute('data-armed')) { btn.removeAttribute('data-armed'); btn.innerHTML = html; btn.className = cls; } }, 1500);
    }
    function editCheckpointName(i, el) { if (!checkpoints[i]) return; recalcSeq++; var val = (el && el.value !== undefined) ? el.value : el; checkpoints[i].name = (val || '').trim() || checkpoints[i].name; if (el && el.value !== undefined) el.value = checkpoints[i].name; var nt = document.querySelector('#plan-table [data-row][data-cp="' + i + '"] [data-name-text]'); if (nt) nt.textContent = checkpoints[i].name; refresh(); scheduleSave(); }
    function editCheckpointKm(i, val) { if (!checkpoints[i]) return; var km = parseFloat(val); if (isNaN(km) || km <= 0 || km >= totalDistKm) { recalc(); return; } var cp = checkpoints[i], wasAnchor = anchorOn(cp); cp.distance_km = Math.round(km * 10) / 10; cp.elevation = interpElev(km); if (wasAnchor) { liveAnchor.anchor_km = cp.distance_km; persistLive(); } checkpoints.sort(function(a, b) { return a.distance_km - b.distance_km; }); if (openCp === i) openCp = checkpoints.indexOf(cp); if (sheetCp === i) sheetCp = checkpoints.indexOf(cp); refresh(); recalc(); scheduleSave(); }
    function editCheckpointMeta(i, field, val) {
        if (!checkpoints[i]) return;
        if (field === 'kind') {
            if (val === 'base' && checkpoints[i].kind !== 'base') checkpoints[i].drop_bag = true;  // a base vie has a drop bag (untick it in the dialog)
            checkpoints[i].kind = val || 'none';
        }
        else if (field === 'stop_min') checkpoints[i].stop_s = (val === null || val === '' || isNaN(parseFloat(val))) ? null : Math.max(0, Math.round(parseFloat(val) * 60));
        else if (field === 'crew' || field === 'drop_bag') checkpoints[i][field] = !!val;
        else if (field === 'cutoff_clock') checkpoints[i].cutoff_clock = (val && /^\d{2}:\d{2}$/.test(val)) ? val : null;
        else if (field === 'target_s') checkpoints[i].target_s = (val === null || val === undefined || isNaN(val)) ? null : Math.max(60, Math.round(val));
        recalc(); scheduleSave();
    }
    function refresh() { renderCpOnMap(); drawOverlays(); }
    // ── POINT DIALOG: kind, assistance, drop bag, name, km — one place, every screen ──
    var POSTE_KINDS = [['none', 'Passage', 'simple repère, pas d\'arrêt'], ['water', 'Eau', 'flasques, arrêt court'], ['full', 'Ravito complet', 'manger, arrêt compté, borne l\'autonomie'], ['base', 'Base vie', 'drop bag, assistance, arrêt long']];
    function glyphHtml(k) { var r = document.querySelector('#glyph-registry-lg [data-kind="' + k + '"]') || document.querySelector('#glyph-registry [data-kind="' + k + '"]'); return r ? r.innerHTML : ''; }
    var STOP_DEFAULT_MIN = { none: 0, water: 2, full: 5, base: 15 };
    // a selected choice is tinted, never filled black: the coloured icons stay visible
    var KIND_ON = { none: 'border-gray-500 bg-gray-100 text-gray-800', water: 'border-blue-500 bg-blue-50 text-blue-800', full: 'border-amber-500 bg-amber-50 text-amber-900', base: 'border-violet-500 bg-violet-50 text-violet-800' };
    var ON = 'border-accent bg-accent-soft text-ink font-semibold', OFF = 'border-gray-200 text-gray-700 bg-surface';
    function stopMinOf(cp) {  // the stop this point gets: its own value, else the global override, else the plan's default for it
        if (cp.stop_s !== null && cp.stop_s !== undefined) return Math.round(cp.stop_s / 60);
        var ov = parseInt((document.getElementById('stop-min') || {}).value, 10);
        if (ov > 0 && (cp.kind || 'none') !== 'none') return ov;
        var pt = planPoint(checkpoints.indexOf(cp));  // the server's stop model (kind, finish time, place in the race)
        if (pt && pt.kind === (cp.kind || 'none') && pt.stop_s !== null && pt.stop_s !== undefined) return Math.round(pt.stop_s / 60);
        return STOP_DEFAULT_MIN[cp.kind || 'none'] || 0;
    }
    var sheetCp = null;
    function sheetOpen() { var sh = document.getElementById('cp-sheet'); return !!sh && !sh.classList.contains('hidden'); }
    function sheetRowVals(i) {
        var tr = document.querySelector('#plan-table [data-row][data-cp="' + i + '"]'); if (!tr) return {};
        var q = function (sel) { var e = tr.querySelector(sel); return e ? e.textContent.trim() : ''; };
        var m = tr.querySelector('[data-margin]'), wx = tr.querySelector('[data-wx]'), lg = tr.querySelector('[data-leg-time]');
        return { wx_title: wx ? (wx.getAttribute('title') || '').replace(/\s*·\s*prévision.*$/, '') : '', target: q('[data-cible-text]'), safe: q('[data-safe]'), fast: q('[data-fast]'), leg: lg ? (lg.getAttribute('data-leg-time') || '') : '', margin: m ? m.textContent.trim() : '', marginCls: m ? m.className.replace(/.*?(text-[a-z]+-\d+).*/, '$1') : '' };
    }
    function renderSheet() {
        var p = document.querySelector('#cp-sheet [data-sheet-panel]'), cp = sheetCp !== null ? checkpoints[sheetCp] : null; if (!p || !cp) return;
        var i = sheetCp, v = sheetRowVals(i), anchored = anchorOn(cp), sec = function (t) { return '<div class="text-[10px] font-medium uppercase tracking-wider text-gray-400 mb-1.5">' + t + '</div>'; };
        var h = '<div class="flex items-center gap-2 mb-2"><span class="w-6 h-6 rounded-full bg-accent text-accent-ink text-[10px] font-bold inline-flex items-center justify-center shrink-0">' + (i + 1) + '</span>'
            + '<input type="text" value="' + esc(cp.name) + '" aria-label="Nom du point" data-cp-name class="flex-1 min-w-0 text-base font-semibold text-gray-900 bg-transparent border-0 border-b border-gray-200 focus:border-gray-900 focus:ring-0 px-0 py-1">'
            + '<button type="button" data-sim="closeSheet" class="w-9 h-9 -mr-2 inline-flex items-center justify-center rounded-full text-gray-500 text-2xl leading-none" aria-label="Fermer">×</button></div>';
        h += '<div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-gray-600 mb-3"><label class="inline-flex items-baseline gap-1">km <input type="number" step="0.1" min="0.1" value="' + cp.distance_km + '" aria-label="km" data-cp-km class="sim-num w-14 text-[13px] tabular-nums text-gray-900 bg-transparent border-0 border-b border-gray-200 focus:border-gray-900 focus:ring-0 px-0 py-0.5"></label>'
            + '<span class="text-gray-300">·</span><span>' + fmtM(cp.elevation || 0) + ' m</span>'
            + (v.leg ? '<span class="text-gray-300">·</span><span>' + esc(v.leg.split('+')[0].trim()) + ' de course depuis le point précédent</span>' : '') + '</div>';  // the weather is said in full below, the stop in « Temps d'arrêt ici »
        if (v.wx_title) h += '<p class="-mt-2 mb-3 text-[12px] text-gray-500">Météo prévue à ton passage : ' + esc(v.wx_title.replace(/\s*·\s*/g, ', ')) + '.</p>';
        var clocks = [['Sécurité', v.safe, 'text-blue-700'], ['Cible', v.target, 'text-gray-900'], ['Optimiste', v.fast, 'text-emerald-700']].filter(function (c) { return c[1]; });
        if (clocks.length) h += '<div class="grid gap-2 mb-4" style="grid-template-columns:repeat(' + clocks.length + ',minmax(0,1fr))">' + clocks.map(function (c) { return '<div class="rounded-lg bg-gray-50 py-1.5 text-center"><div class="text-[10px] uppercase tracking-wider text-gray-400">' + c[0] + '</div><div class="text-lg font-bold tabular-nums ' + c[2] + '">' + esc(c[1]) + '</div></div>'; }).join('') + '</div>';
        // the time he wants to pass here: empty = the plan's own (shown as the placeholder)
        var pt = planPoint(i), pinned = cp.target_s !== null && cp.target_s !== undefined;
        var est = pt && pt.clock_s !== null && pt.clock_s !== undefined ? pt.clock_s : null;
        var auto = pinned ? (pt && pt.auto_clock_s !== null && pt.auto_clock_s !== undefined ? pt.auto_clock_s : null) : est;
        var pinAbs = pinned ? (pt && pt.pin_clock_s !== null && pt.pin_clock_s !== undefined ? pt.pin_clock_s : startOffset() + cp.target_s + clockShiftAt(cp.target_s)) : null;  // on the race's clock (a daylight-saving change)
        h += sec('Heure de passage visée') + '<div class="flex items-center gap-1.5 mb-1">'
            + '<input type="text" data-pin-in inputmode="numeric" autocomplete="off" maxlength="5" value="' + (pinned ? fmtClock(pinAbs) : '') + '" placeholder="' + (auto !== null ? fmtClock(auto) : 'hh:mm') + '" aria-label="Heure de passage visée" class="sim-num w-20 h-9 px-2 rounded-lg border-2 ' + (pinned ? 'border-accent bg-accent-soft' : 'border-gray-200') + ' text-[15px] font-semibold tabular-nums text-center text-gray-900 placeholder:text-gray-400 placeholder:font-normal">'
            + '<button type="button" data-pin-go class="h-9 px-3 rounded-lg border-2 text-[13px] ' + OFF + '">Fixer</button>'
            // this point's time back on the estimate (« Revenir aux estimations » puts back everything he set)
            + (pinned ? '<button type="button" data-pin-auto class="h-9 px-3 rounded-lg border-2 text-[13px] whitespace-nowrap ' + OFF + '">Revenir à l\'estimation</button>' : '') + '</div>';
        h += '<p data-pin-err class="hidden text-[11px] text-red-600 mb-1">Heure non comprise : écris-la comme 07:27.</p>';
        if (pinned && pt && pt.pin_clamped) h += '<p class="text-[11px] text-red-700 mb-1">' + fmtClock(pinAbs) + ' est impossible à tenir depuis le point d\'avant (arrêts compris) : le plan vise ' + fmtClock(est) + '.</p>';
        h += '<p data-pin-help class="text-[11px] text-gray-400 mb-4">' + (pinned
            ? '<span class="inline-flex text-accent align-middle">' + glyphHtml('pin').replace('w-6 h-6', 'w-3 h-3') + '</span> Fixée par toi' + (dayOf(pinAbs) ? ', ' + dayOf(pinAbs) : '') + ' à ' + fmtClock(pinAbs) + '. Les autres heures s\'ajustent autour.' + (auto !== null ? ' Estimation : ' + fmtClock(auto) + '.' : '')
            : 'Vide = l\'heure du plan' + (est !== null ? ' (' + fmtClock(est) + ')' : '') + '. Tape l\'heure où tu veux passer ici : le reste du plan s\'ajuste autour.') + '</p>';
        var kind = cp.kind || 'none', kdesc = '';
        h += sec('Type de poste') + '<div class="grid grid-cols-4 gap-1.5 mb-1.5">' + POSTE_KINDS.map(function (k) { var on = kind === k[0]; if (on) kdesc = k[2]; return '<button type="button" data-k="' + k[0] + '" aria-pressed="' + on + '" class="flex flex-col items-center gap-1.5 rounded-lg border-2 py-2.5 text-[12px] leading-none ' + (on ? KIND_ON[k[0]] + ' font-semibold' : 'border-gray-200 text-gray-600 bg-white') + '"><span class="inline-flex">' + glyphHtml(k[0]) + '</span>' + k[1].replace('Ravito complet', 'Ravito') + '</button>'; }).join('') + '</div>';
        h += '<p class="text-[11px] text-gray-400 mb-2 min-h-4">' + esc(kdesc) + '</p>';
        var own = cp.stop_s !== null && cp.stop_s !== undefined, cur = stopMinOf(cp);
        h += sec('Temps d\'arrêt ici') + '<div class="flex flex-wrap items-center gap-1.5 mb-1">' + [0, 2, 5, 10, 15, 30].map(function (m) { var on = cur === m; return '<button type="button" data-stop="' + m + '" aria-pressed="' + on + '" class="h-9 min-w-[44px] px-2 rounded-lg border-2 text-[13px] tabular-nums ' + (on ? ON : OFF) + '">' + (m ? m + '\'' : '0') + '</button>'; }).join('')
            + '<label class="inline-flex items-center gap-1 text-[12px] text-gray-500 ml-1">ou <input type="number" data-stop-custom inputmode="numeric" min="0" max="240" step="1" value="' + (([0, 2, 5, 10, 15, 30].indexOf(cur) < 0) ? cur : '') + '" placeholder="…" aria-label="Temps d\'arrêt en minutes" class="sim-num w-14 h-9 px-1 rounded-lg border border-gray-200 text-[13px] tabular-nums text-center text-gray-900"> min</label></div>';
        h += own ? '<div class="flex flex-wrap items-center gap-x-2 gap-y-1 mb-4"><span class="text-[11px] text-gray-400">Réglé pour ce point.</span><button type="button" data-stop-auto class="h-9 px-3 rounded-lg border-2 text-[13px] whitespace-nowrap ' + OFF + '">Revenir à l\'estimation</button></div>'
            : '<p class="text-[11px] text-gray-400 mb-4">Valeur par défaut, selon le type de poste et ta durée de course. Les heures qui suivent en tiennent compte.</p>';
        h += '<div class="flex gap-2 mb-5">' + [['crew', 'Assistance', 'crew'], ['drop_bag', 'Drop bag', 'bag']].map(function (t) { var on = !!cp[t[0]]; return '<button type="button" data-toggle="' + t[0] + '" aria-pressed="' + on + '" class="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg border-2 py-2 text-[12px] ' + (on ? ON : OFF) + '"><span class="inline-flex">' + glyphHtml(t[2]) + '</span>' + t[1] + '</button>'; }).join('') + '</div>';
        h += '<button type="button" data-del class="w-full h-10 rounded-lg border border-gray-200 text-sm text-gray-500">Supprimer ce point</button>';
        p.innerHTML = h;
        p.onclick = function (ev) {
            var k = ev.target.closest && ev.target.closest('[data-k]'), t = ev.target.closest && ev.target.closest('[data-toggle]');
            var st = ev.target.closest && ev.target.closest('[data-stop]'), sa = ev.target.closest && ev.target.closest('[data-stop-auto]');
            if (k) { editCheckpointMeta(i, 'kind', k.getAttribute('data-k')); renderSheet(); }
            else if (t) { var f = t.getAttribute('data-toggle'); editCheckpointMeta(i, f, !checkpoints[i][f]); renderSheet(); }
            else if (st) { editCheckpointMeta(i, 'stop_min', st.getAttribute('data-stop')); renderSheet(); }
            else if (sa) { editCheckpointMeta(i, 'stop_min', null); renderSheet(); }
            else if (ev.target.closest && ev.target.closest('[data-pin-go]')) { if (commitPin(i, p.querySelector('[data-pin-in]').value)) renderSheet(); }
            else if (ev.target.closest && ev.target.closest('[data-pin-auto]')) { var pi = p.querySelector('[data-pin-in]'); if (pi) pi.value = ''; commitPin(i, ''); renderSheet(); }
            else if (ev.target.closest && ev.target.closest('[data-del]')) confirmRemove(ev.target.closest('[data-del]'), i);
        };
        var nameIn = p.querySelector('[data-cp-name]'); if (nameIn) nameIn.addEventListener('change', function () { editCheckpointName(i, this); });
        var kmIn = p.querySelector('[data-cp-km]'); if (kmIn) kmIn.addEventListener('change', function () { editCheckpointKm(i, this.value); });
        var sc = p.querySelector('[data-stop-custom]'); if (sc) sc.addEventListener('change', function () { editCheckpointMeta(i, 'stop_min', this.value === '' ? null : this.value); renderSheet(); });
        // typed then left: committed, the dialog redraws with the next table (a click on « Automatique » still lands)
        var pin = p.querySelector('[data-pin-in]');
        if (pin) {
            pin.addEventListener('change', function () { commitPin(i, this.value); });
            pin.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); if (commitPin(i, this.value)) { this.blur(); renderSheet(); } } });
        }
    }
    function planPoint(i) { return planData ? planData.points.filter(function (p) { return p.cp_index === i; })[0] || null : null; }
    function startOffset() { var sp = startParts(); return sp.h * 3600 + sp.m * 60; }
    // « 07:27 », « 7h27 », « 727 », « 0727 » → seconds after midnight, null if not a time
    function parseClock(v) {
        var m = /^(\d{1,2})\s*[:hH.,]?\s*(\d{2})$/.exec(String(v || '').trim()); if (!m) return null;
        var hh = parseInt(m[1], 10), mm = parseInt(m[2], 10);
        return (hh > 23 || mm > 59) ? null : hh * 3600 + mm * 60;
    }
    // -- the plan's clock (tests/test_plan_clock.py runs this block through node): the start's offset + the seconds after
    // the start + the daylight-saving shifts in force (planData.clock_switches, the server's PlanClock) --
    function clockShiftAt(e) { var sw = (planData && planData.clock_switches) || [], s = 0; for (var i = 0; i < sw.length; i++) if (e >= sw[i].at_elapsed_s) s += sw[i].shift_s; return s; }
    // the seconds after the start at which the plan's clock reads abs: two on the repeated autumn hour, none inside the
    // spring gap (then read with the shift before the switch, as the server does)
    function elapsedAtClock(abs) {
        var sw = (planData && planData.clock_switches) || [], start = startOffset(), out = [], over = null, shift = 0, lo = -Infinity;
        for (var i = 0; i <= sw.length; i++) {
            var hi = i < sw.length ? sw[i].at_elapsed_s : Infinity, e = abs - start - shift;
            if (e >= lo && e < hi) out.push(e); else if (e >= hi && over === null) over = e;
            if (i < sw.length) { lo = hi; shift += sw[i].shift_s; }
        }
        return out.length ? out : (over === null ? [] : [over]);
    }
    // a clock does not say which day, and reads twice on the repeated autumn hour: the occurrence after the start closest
    // to the plan's own time there (nearE, seconds after the start), as the server reads a passage typed on race day
    function pinElapsed(clockS, nearE) {
        var best = null;
        for (var d = 0; d < 8; d++) { var c = elapsedAtClock(clockS + d * 86400); for (var k = 0; k < c.length; k++) { var e = c[k]; if (e <= 0) continue; if (best === null || Math.abs(e - nearE) < Math.abs(best - nearE)) best = e; } }
        return best;
    }
    // -- end of the plan's clock --
    // « sam. » with a race date, « jour 2 » without, nothing on the start day of an undated race
    function dayOf(abs) {
        var n = Math.floor(abs / 86400), d = raceDate;
        if (d) { try { return new Date(new Date(d + 'T00:00').getTime() + n * 86400e3).toLocaleDateString('fr-FR', { weekday: 'long' }); } catch (e) {} }
        return n > 0 ? 'jour ' + (n + 1) : '';
    }
    // pin (or unpin, when empty) the passage time of point i; false when the text is not a time
    function commitPin(i, raw) {
        var cp = checkpoints[i], err = document.querySelector('#cp-sheet [data-pin-err]'); if (!cp) return false;
        var val = null;
        if (String(raw || '').trim() !== '') {
            var c = parseClock(raw);
            if (c === null) { if (err) err.classList.remove('hidden'); return false; }
            var pt = planPoint(i), nearE = pt && pt.elapsed_s !== null && pt.elapsed_s !== undefined ? pt.elapsed_s : (predictClockAt(cp.distance_km) || startOffset()) - startOffset();
            val = pinElapsed(c, nearE);
        }
        if (err) err.classList.add('hidden');
        var cur = (cp.target_s === undefined) ? null : cp.target_s;
        if (val !== cur) editCheckpointMeta(i, 'target_s', val);
        return true;
    }
    // planned clock at any km: linear inside the leg that contains it (rows carry cumulative time and stops)
    function predictClockAt(km) {
        if (isNaN(km) || km <= 0 || km >= totalDistKm) return null;
        var sp = startParts(), start = sp.h * 3600 + sp.m * 60, prevCum = 0;
        for (var i = 0; i < rowRanges.length; i++) {
            var a = rowRanges[i][0], b = rowRanges[i][1], r = rowRanges[i][2], cum = parseFloat(r.getAttribute('data-cum')) || 0, stops = parseFloat(r.getAttribute('data-stops')) || 0;
            if (km > a && km <= b) return start + prevCum + (cum - prevCum) * (km - a) / Math.max(0.01, b - a) + stops;
            prevCum = cum;
        }
        return null;
    }
    function openAddSheet() {
        var sh = document.getElementById('cp-sheet'), p = document.querySelector('#cp-sheet [data-sheet-panel]'); if (!sh || !p) return;
        sheetCp = null;
        p.innerHTML = '<div class="flex items-center gap-2 mb-3"><span class="w-6 h-6 rounded-full bg-accent text-accent-ink text-base inline-flex items-center justify-center shrink-0 leading-none">+</span><span class="flex-1 text-base font-semibold text-gray-900">Ajouter un point</span><button type="button" data-sim="closeSheet" class="w-9 h-9 -mr-2 inline-flex items-center justify-center rounded-full text-gray-500 text-2xl leading-none" aria-label="Fermer">×</button></div>'
            + '<label class="block text-[10px] font-medium uppercase tracking-wider text-gray-400 mb-1">Nom</label><input type="text" data-add-name placeholder="Ravito, col, village…" aria-label="Nom du nouveau point" class="w-full h-10 px-3 rounded-lg border border-gray-200 text-sm text-gray-900 mb-3">'
            + '<label class="block text-[10px] font-medium uppercase tracking-wider text-gray-400 mb-1">Kilomètre</label><div class="flex items-center gap-2 mb-1"><input type="number" data-add-km inputmode="decimal" step="0.1" min="0.1" max="' + totalDistKm + '" placeholder="0,0" aria-label="km du nouveau point" class="sim-num w-28 h-10 px-3 rounded-lg border border-gray-200 text-sm tabular-nums text-gray-900"><span class="text-xs text-gray-400">entre 0,1 et ' + fmtKm(totalDistKm) + ' km</span></div>'
            + '<p data-add-eta class="text-[12px] text-gray-500 mb-1 min-h-4"></p><p data-add-err class="hidden text-[11px] text-red-600 mb-2"></p>'
            + '<button type="button" data-add-go class="mt-3 w-full h-11 rounded-full bg-accent text-accent-ink text-sm font-semibold">Ajouter le point</button>'
            + '<p class="pf-addtip">Astuce : double-clic sur le profil pour placer un point, glisse un point pour le déplacer.</p>';  // shown with a mouse only (CSS)
        p.onclick = function (ev) {
            if (!(ev.target.closest && ev.target.closest('[data-add-go]'))) return;
            var n = p.querySelector('[data-add-name]').value.trim(), km = parseFloat(p.querySelector('[data-add-km]').value), err = p.querySelector('[data-add-err]');
            if (!n) { err.textContent = 'Donne un nom au point.'; err.classList.remove('hidden'); return; }
            if (isNaN(km) || km <= 0 || km >= totalDistKm) { err.textContent = 'Le kilomètre doit être entre 0,1 et ' + fmtKm(totalDistKm) + '.'; err.classList.remove('hidden'); return; }
            closeSheet(); pushCheckpoint(n, km);
        };
        p.querySelector('[data-add-km]').addEventListener('input', function () {
            var c = predictClockAt(parseFloat(this.value)), e = p.querySelector('[data-add-eta]');
            e.textContent = c === null ? '' : 'Passage prévu vers ' + fmtClock(c) + (hasRealTarget() ? ' avec ton temps visé' : ' d\'après la prédiction') + '.';
        });
        showSheet(sh);
        setTimeout(function () { try { p.querySelector('[data-add-name]').focus(); } catch (e) {} }, 50);
    }
    function openSheet(i, mode) { var sh = document.getElementById('cp-sheet'); if (!sh || !checkpoints[i]) return; if (sheetCp === i && sheetOpen() && !mode) { closeSheet(); return; } sheetCp = i; renderSheet(); showSheet(sh); if (mode === 'pin') setTimeout(function () { var pin = sh.querySelector('[data-pin-in]'); if (pin) { try { pin.focus(); } catch (e) {} } }, 40); }
    function closeSheet() { var sh = document.getElementById('cp-sheet'); if (sh) hideSheet(sh); sheetCp = null; }
    function refreshSheet() { if (sheetCp === null || !sheetOpen()) return; var ae = document.activeElement; if (ae && ae.closest && ae.closest('#cp-sheet') && (ae.type === 'text' || ae.type === 'number')) return; renderSheet(); }
    var KIND_LABEL = { water: 'eau', full: 'ravito complet', base: 'base vie' };
    function cpPopupHtml(cp, i, pt) {
        var h = '<b>' + (i + 1) + ' · ' + esc(cp.name) + '</b><div class="text-gray-500">km ' + fmtKm(cp.distance_km) + ' · ' + fmtM(cp.elevation || 0) + ' m</div>';
        if (pt && pt.clock_s !== null && pt.clock_s !== undefined) h += '<div class="mt-1 text-[15px] font-bold tabular-nums">' + fmtClock(pt.clock_s) + '</div>';
        if (pt && pt.cutoff_clock) h += '<div class="' + (pt.cutoff_margin_s < 0 ? 'text-red-600 font-semibold' : 'text-gray-600') + '">barrière ' + esc(pt.cutoff_clock) + (pt.cutoff_margin_s !== null && pt.cutoff_margin_s !== undefined ? ' · ' + fmtMargin(pt.cutoff_margin_s) : '') + '</div>';
        var tags = []; if (KIND_LABEL[cp.kind]) tags.push(KIND_LABEL[cp.kind]); if (cp.crew) tags.push('assistance'); if (cp.drop_bag) tags.push('drop bag');
        if (tags.length) h += '<div class="text-gray-500">' + tags.join(' · ') + '</div>';
        if (pt && pt.temp !== null && pt.temp !== undefined) h += '<div class="text-gray-400">' + Math.round(pt.temp) + '°</div>';
        return h;
    }
    function renderCpOnMap() {
        if (!map || !map.getSource) return;
        cpMarkerEls.forEach(function(m) { m.remove(); }); cpMarkerEls = [];
        var switchIdx = (planData && planData.scenarios) ? planData.scenarios.switch_cp_index : null;
        checkpoints.forEach(function(cp, i) {
            var c = findCoordAtKm(cp.distance_km); if (!c) return;
            var pt = planData ? planData.points.filter(function (p) { return p.cp_index === i; })[0] : null;
            var late = pt && pt.cutoff_margin_s !== null && pt.cutoff_margin_s !== undefined && pt.cutoff_margin_s < 0;
            var markerEl = document.createElement('div');
            markerEl.className = 'cp-marker' + (late ? ' late' : '');
            markerEl.textContent = i + 1; markerEl.title = cp.name;
            markerEl.addEventListener('mouseenter', function () { syncChart(cp.distance_km); });
            var m = new maplibregl.Marker({ element: markerEl, anchor: 'center' }).setLngLat([c[1], c[0]]).setPopup(new maplibregl.Popup({ maxWidth: '240px', offset: 14, closeButton: false }).setHTML(cpPopupHtml(cp, i, pt))).addTo(map);
            cpMarkerEls.push(m);
        });
    }

    // ── RECALC (server) + PLAN DATA ──
    function startParts() { var v = startVal || '06:00'; var p = v.split(':'); return { h: parseInt(p[0], 10) || 0, m: parseInt(p[1], 10) || 0 }; }
    var recalcSeq = 0, recalcTimer = null, recalcCtl = null, pendingTimer = null;
    function recalc() { if (gone) return; if (recalcTimer) clearTimeout(recalcTimer); recalcTimer = setTimeout(recalcNow, 120); }
    function setPending(on) { var t = document.getElementById('plan-table'); if (t) t.classList.toggle('opacity-60', !!on); }
    function recalcNow() {
        recalcTimer = null; updateHero();
        var h = parseInt(document.getElementById('target-h').value) || 0, m = parseInt(document.getElementById('target-m').value) || 0, ts = h * 3600 + m * 60;
        var b = new URLSearchParams();
        if (!currentRouteId) b.append('course_json', document.getElementById('courseJsonData').value);
        b.append('checkpoints_json', JSON.stringify(checkpoints));
        if (ts > 0 && hasRealTarget()) b.append('target_time_s', ts); if (currentHeatFactor > 1) b.append('heat_factor', currentHeatFactor);  // no objective: the server reads the estimate again
        var sp = startParts(); b.append('start_hour', sp.h); b.append('start_minute', sp.m);
        // the date and the fetched weather's zone as the page has them, ahead of the save: night by the sun at once
        b.append('race_date', raceDate || '');
        if (currentWeather && !currentWeather.error) { if (currentWeather.tz) b.append('wx_tz', currentWeather.tz); if (currentWeather.utc_offset_s !== undefined && currentWeather.utc_offset_s !== null) b.append('wx_offset_s', currentWeather.utc_offset_s); if (currentWeather.date) b.append('wx_date', currentWeather.date); }
        if (currentHourly && !(currentRouteId && hourlySaved)) b.append('hourly_json', JSON.stringify(currentHourly)); if (currentRouteId) b.append('route_id', currentRouteId);
        if (liveAnchor) { b.append('anchor_km', liveAnchor.anchor_km); b.append('anchor_clock', liveAnchor.anchor_clock); }
        var stEl = document.getElementById('stop-min'); if (stEl) b.append('stop_minutes', parseInt(stEl.value) || 0);  // empty = 0: the defaults (not the last saved value)
        var out = document.getElementById('passage-times-result'), seq = ++recalcSeq;
        if (recalcCtl) { try { recalcCtl.abort(); } catch (e) {} }
        recalcCtl = window.AbortController ? new AbortController() : null;
        if (pendingTimer) clearTimeout(pendingTimer); pendingTimer = setTimeout(function () { if (seq === recalcSeq) setPending(true); }, 150);
        fetch('/partials/simulator/passage-times', { method: 'POST', body: b, signal: recalcCtl ? recalcCtl.signal : undefined }).then(function(r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); }).then(function(html) {
            if (seq !== recalcSeq) return;
            if (pendingTimer) clearTimeout(pendingTimer); setPending(false);
            recalcError(false); planVersion++;
            var ae = document.activeElement;
            if (ae && out.contains(ae) && inProgress(ae)) {
                // he is typing in a field: leave it alone and fetch a fresh table once he leaves it
                ae.addEventListener('blur', function () { setTimeout(function () { if (seq === recalcSeq) recalc(); }, 0); }, { once: true });
                return;
            }
            swapTable(html);
        }).catch(function (err) { if (seq !== recalcSeq || (err && err.name === 'AbortError')) return; if (pendingTimer) clearTimeout(pendingTimer); setPending(false); recalcError(true); });
    }
    var planVersion = 0;  // bumped on every plan change; the other tabs reload when shown if stale
    function recalcError(on) { var el = document.getElementById('recalc-error'); if (el) el.classList.toggle('hidden', !on); }
    // a field is "in progress" when its value differs from what was last committed (change) or it was keyed into moments ago
    var typingEl = null, typingAt = 0;
    function inProgress(el) { return el.tagName === 'INPUT' && (el.value !== el.defaultValue || (el === typingEl && Date.now() - typingAt < 1500)); }
    var renderedCps = [];
    function focusKey(el) {
        var tr = el.closest('[data-row]'); if (!tr) return null;
        var det = !!el.closest('[data-detail]'), n = parseInt(tr.getAttribute('data-cp'), 10);
        if (isNaN(n) || !renderedCps[n]) return null;
        var k = { cp: renderedCps[n], det: det, label: el.getAttribute('aria-label') || '' };
        try { k.ss = el.selectionStart; k.se = el.selectionEnd; } catch (e) {}
        return k;
    }
    function refocus(k) {
        if (!k) return; var i = checkpoints.indexOf(k.cp); if (i < 0) return;
        var el = document.querySelector('#plan-table ' + (k.det ? '[data-detail="' + i + '"]' : '[data-row][data-cp="' + i + '"]') + ' [aria-label="' + k.label + '"]'); if (!el) return;
        try { el.focus({ preventScroll: true }); if (k.ss !== undefined && k.ss !== null) el.setSelectionRange(k.ss, k.se); } catch (e) {}
    }
    function swapTable(html) {
        var out = document.getElementById('passage-times-result'), ae = document.activeElement, k = (ae && out.contains(ae)) ? focusKey(ae) : null;
        // morph: unchanged cells are left alone (no blink, focus and selection survive natively)
        if (window.Idiomorph) { try { Idiomorph.morph(out, html, { morphStyle: 'innerHTML' }); } catch (e) { out.innerHTML = html; } } else { out.innerHTML = html; }
        afterTable(); if (document.activeElement !== ae) refocus(k); focusNewRow();
    }
    function afterTable() {
        renderedCps = checkpoints.slice();
        var pd = document.getElementById('plan-data'); planData = pd ? JSON.parse(pd.textContent) : null;
        if (planData && planData.estimate_s) {  // the estimate read with this edit: the hero, the field and the slider follow it
            predictedTotalS = planData.estimate_s;
            if (!objectiveSet && !heroOpen()) fieldToEstimate();
        }
        drawOverlays(); bindRows(); syncSlider(); labelDays(); applyPhoneState(); renderCpOnMap(); refreshSheet(); fillSwitchSelect(); updateHero();
    }
    // the switch-point choice follows the checkpoints
    function fillSwitchSelect() {
        var sel = document.querySelector('[data-switch-select]'); if (!sel) return;
        var cur = sel.value || sel.getAttribute('data-value') || '';
        while (sel.options.length > 1) sel.remove(1);
        checkpoints.forEach(function (cp) { var o = document.createElement('option'); o.value = cp.distance_km; o.textContent = cp.name + ' · km ' + fmtKm(cp.distance_km); sel.appendChild(o); });
        var found = false; Array.prototype.forEach.call(sel.options, function (o) { if (cur !== '' && Math.abs(parseFloat(o.value) - parseFloat(cur)) < 0.15) { o.selected = true; found = true; } });
        if (!found) sel.selectedIndex = 0;
    }

    // ── OBJECTIVE: the number is the control ──
    var sliderMin = 0, sliderMax = 0;
    function currentTargetS() { var h = parseInt(document.getElementById('target-h').value) || 0, m = parseInt(document.getElementById('target-m').value) || 0; return h * 3600 + m * 60; }
    function hasRealTarget() { return objectiveSet && currentTargetS() > 0; }
    function syncSlider() {
        var sl = document.getElementById('obj-slider'), est = document.getElementById('obj-est');
        if (!sl || !predictedTotalS) { if (est) est.classList.add('hidden'); return; }
        sliderMin = Math.round(predictedTotalS * 0.8 / 300) * 300; sliderMax = Math.round(predictedTotalS * 1.35 / 300) * 300;
        var ts = currentTargetS() || predictedTotalS;
        sliderMin = Math.min(sliderMin, Math.floor(ts / 300) * 300); sliderMax = Math.max(sliderMax, Math.ceil(ts / 300) * 300);
        sl.value = Math.round((ts - sliderMin) / (sliderMax - sliderMin) * 100);
        sl.title = 'Temps visé ' + fmtHM(ts) + ' · glisse : toutes les heures se recalculent';
        if (est) {
            var p = Math.max(0, Math.min(1, (predictedTotalS - sliderMin) / (sliderMax - sliderMin)));
            est.style.left = 'calc(9px + ' + (p * 100).toFixed(2) + '% - ' + (p * 18).toFixed(1) + 'px)';
            est.title = 'estimé ' + fmtHM(predictedTotalS) + ' · clic : revenir à l\'estimation';
            est.classList.remove('hidden'); est.classList.toggle('pointer-events-none', !hasRealTarget());
        }
    }
    function sliderToS(val) { var s = sliderMin + (parseFloat(val) / 100) * (sliderMax - sliderMin); return Math.round(s / 300) * 300; }
    function previewObjective(val) {
        var ts = sliderToS(val);
        var t = document.getElementById('hero-num'); if (t) t.textContent = fmtHM(ts);
        if (!planData || !planData.points.length) return;
        var last = planData.points[planData.points.length - 1], totalStops = last.stops_s || 0;
        // race day: the clocks up to the anchor are real, only what remains scales
        var anchor = document.querySelector('#plan-table [data-anchor]'), aCum = anchor ? (parseFloat(anchor.getAttribute('data-cum')) || 0) : 0;
        var curBudget = (last.cum_s || 0) - aCum, newBudget = Math.max(60, ts - totalStops - aCum), f = curBudget > 0 ? newBudget / curBudget : 1;
        var safe = planData.scenarios ? 1 + planData.scenarios.safe_pct / 100 : null, fast = planData.scenarios ? 1 - planData.scenarios.fast_pct / 100 : null;
        document.querySelectorAll('#plan-table [data-row]').forEach(function (r) {
            if (r.hasAttribute('data-passed') || r.hasAttribute('data-pinned')) return;  // a pinned time does not move with the objective
            var cum = parseFloat(r.getAttribute('data-cum')), stops = parseFloat(r.getAttribute('data-stops') || '0'); if (isNaN(cum)) return;
            var start = planData.start_offset_s + aCum, rest = cum - aCum, clk = start + rest * f + stops;
            var inp = r.querySelector('[data-cible]'); if (inp) inp.value = fmtClock(clk);
            var txt = r.querySelector('[data-cible-text]'); if (txt) txt.textContent = fmtClock(clk);
            r.querySelectorAll('[data-safe], [data-range-safe]').forEach(function (sf) { if (safe) sf.textContent = fmtClock(start + (rest * f + stops) * safe); });  // the elapsed time scaled
            r.querySelectorAll('[data-fast], [data-range-fast]').forEach(function (fs) { if (fast) fs.textContent = fmtClock(start + (rest * f + stops) * fast); });
        });
    }
    function commitObjective(val) { var ts = sliderToS(val); setTarget(Math.floor(ts / 3600), Math.round((ts % 3600) / 60)); }
    // phone: the slider sits in the fold, so a touch on it only becomes an objective change once the finger
    // clearly moves sideways; a vertical move is a page scroll (touch-action: pan-y hands it to the browser)
    (function () {
        var guard = document.getElementById('obj-guard'), sl = document.getElementById('obj-slider'); if (!guard || !sl) return;
        var g = null;
        function valAt(clientX) { var r = sl.getBoundingClientRect(), p = (clientX - r.left - 9) / Math.max(1, r.width - 18); return Math.round(Math.max(0, Math.min(1, p)) * 100); }
        guard.addEventListener('pointerdown', function (ev) { g = { x: ev.clientX, y: ev.clientY, id: ev.pointerId, mode: null }; });
        guard.addEventListener('pointermove', function (ev) {
            if (!g) return; var dx = ev.clientX - g.x, dy = ev.clientY - g.y;
            if (!g.mode) { if (Math.abs(dx) > 8 && Math.abs(dx) > Math.abs(dy)) { g.mode = 'h'; try { guard.setPointerCapture(g.id); } catch (e) {} } else if (Math.abs(dy) > 8) { g.mode = 'v'; } else return; }
            if (g.mode === 'h') { ev.preventDefault(); var v = valAt(ev.clientX); sl.value = v; previewObjective(v); }
        });
        guard.addEventListener('pointerup', function (ev) {
            if (!g) return; var gg = g; g = null;
            if (gg.mode === 'h') { commitObjective(sl.value); return; }
            if (gg.mode) return;
            // a plain tap: on the « estimé » tick → back to the estimate, elsewhere → that objective
            var est = document.getElementById('obj-est');
            if (est && !est.classList.contains('hidden')) { var er = est.getBoundingClientRect(); if (Math.abs(ev.clientX - (er.left + er.width / 2)) < 14) { resetTarget(); return; } }
        });
        guard.addEventListener('pointercancel', function () { g = null; });
    })();
    // heroPrev: the objective last committed (on opening, then by the slider or « Revenir à l'estimation » while open)
    var heroPrev = null;
    function pad2(n) { return (n < 10 ? '0' : '') + n; }
    function fieldToEstimate() { var h = Math.floor(predictedTotalS / 3600), m = Math.round((predictedTotalS % 3600) / 60); if (m === 60) { h += 1; m = 0; } document.getElementById('target-h').value = h; document.getElementById('target-m').value = pad2(m); }
    function heroOpen() { var e = document.getElementById('hero-edit'); return !!e && !e.classList.contains('hidden'); }
    function heroEdit() {
        var b = document.getElementById('hero-time'), e = document.getElementById('hero-edit'), th = document.getElementById('target-h'); if (!b || !e) return;
        heroPrev = { h: parseInt(th.value, 10) || 0, m: parseInt(document.getElementById('target-m').value, 10) || 0 };
        b.classList.add('hidden'); e.classList.remove('hidden'); e.classList.add('inline-flex');
        var op = document.getElementById('obj-panel'); if (op) { op.classList.remove('hidden'); syncSlider(); }
        try { th.focus(); th.select(); } catch (err) {}
    }
    // commit: keep what is typed (else back to the last committed value); refocus: the number button gets the focus back (keyboard, OK)
    function heroClose(commit, refocus) {
        var b = document.getElementById('hero-time'), e = document.getElementById('hero-edit'); if (!e || e.classList.contains('hidden')) return;
        e.classList.add('hidden'); e.classList.remove('inline-flex'); b.classList.remove('hidden');
        var op = document.getElementById('obj-panel'); if (op) op.classList.add('hidden');
        var th = document.getElementById('target-h'), tm = document.getElementById('target-m');
        var h = parseInt(th.value, 10), m = parseInt(tm.value, 10), valid = !isNaN(h) && h >= 0 && h < 100 && (tm.value === '' || (!isNaN(m) && m >= 0 && m < 60)) && (h > 0 || m > 0);
        if (commit && valid) { if (isNaN(m)) m = 0; th.value = h; tm.value = pad2(m); if (!heroPrev || h !== heroPrev.h || m !== heroPrev.m) setTarget(h, m); }
        else if (heroPrev) { th.value = heroPrev.h; tm.value = pad2(heroPrev.m); }
        heroPrev = null;
        if (!objectiveSet) fieldToEstimate();  // the estimate may have moved while the editor was open
        if (refocus) { try { b.focus({ preventScroll: true }); } catch (err) {} }
    }

    // ── SAVE ──
    var saveTimer = null, saveTail = Promise.resolve(), editVersion = 0, savedVersion = 0, hourlySaved = false;
    function setStatus(state) {
        var el = document.getElementById('save-status'); if (!el) return;
        el.innerHTML = state === 'error'
            ? '<button type="button" data-sim="retrySave">Non enregistré · réessayer</button>'
            : (state === 'saving' ? 'Enregistrement…' : 'Enregistré');
        el.classList.remove('hidden');
        el.setAttribute('role', 'status');
        el.setAttribute('data-state', state);
    }
    function saveRoute() {
        clearTimeout(saveTimer); saveTimer = null;
        setStatus('saving');
        var version = editVersion, b = new URLSearchParams();
        var course = document.getElementById('courseJsonData').value;
        b.append('checkpoints_json', JSON.stringify(checkpoints));
        b.append('name', (raceName || '').trim() || 'Parcours');
        // only an objective he set is saved: the estimate the field shows until he moves it is not one
        if (hasRealTarget()) b.append('target_time_s', currentTargetS());
        b.append('target_v', '2');
        b.append('race_date', raceDate || '');
        var sp = startParts(); b.append('start_hour', sp.h); b.append('start_minute', sp.m); b.append('sport_type', savedSportType || 'trail');
        var stopEl = document.getElementById('stop-min'); if (stopEl) b.append('stop_minutes', parseInt(stopEl.value) || 0);  // empty = 0: the defaults
        var withWeather = !!currentWeather;
        b.append('weather_json', withWeather ? JSON.stringify(currentWeather) : '');
        // Serialize writes, including the initial creation, so an older request
        // cannot overwrite a newer plan or create a second route.
        var pending = saveTail.then(function () {
            if (currentRouteId) b.append('route_id', currentRouteId); else b.append('course_json', course);
            // Browsers reject keepalive bodies above 64 KiB; large weather/point
            // payloads still use the awaited navigation guard.
            return fetch('/api/simulator/routes', { method: 'POST', body: b, keepalive: !!currentRouteId && new Blob([b.toString()]).size < 60000, signal: AbortSignal.timeout(15000) });
        }).then(function (r) {
            if (!r.ok) throw new Error('Sauvegarde refusée');
            return r.json();
        }).then(function (d) {
            if (!d.id) throw new Error('Sauvegarde incomplète');
            currentRouteId = d.id;
            savedVersion = version;
            if (version === editVersion) setStatus('saved');
            if (withWeather) hourlySaved = true;
            planVersion++;
            return d.id;
        }).catch(function (error) { setStatus('error'); throw error; });
        saveTail = pending.catch(function () {});
        return pending;
    }
    function scheduleSave() {
        if (gone) return;
        editVersion++; setStatus('saving'); clearTimeout(saveTimer);
        saveTimer = setTimeout(function () { saveRoute().catch(function () {}); }, 800);
    }
    async function flushSave() {
        heroClose(true);
        clearTimeout(saveTimer); saveTimer = null;
        await saveTail;
        while (savedVersion !== editVersion) await saveRoute();
    }
    window.paceforgeBeforeLeave = flushSave;
    function backgroundSave() { if (document.visibilityState === 'hidden') flushSave().catch(function () {}); }
    listen(document, 'visibilitychange', backgroundSave);
    listen(window, 'pagehide', flushOnHide);
    function flushOnHide() { flushSave().catch(function () {}); }
    function onNameChange() { scheduleSave(); }
    function _saveThenOpen(urlFn) {
        var w = window.open('', '_blank'); if (w) w.opener = null;
        saveRoute().then(function (id) { if (w) w.location = urlFn(id); }).catch(function () { if (w) w.close(); });
    }
    function _saveThenDownload(urlFn) {
        closeMenus();
        saveRoute().then(function (id) {
            var a = document.createElement('a'); a.href = urlFn(id); a.download = '';
            document.body.appendChild(a); a.click(); a.remove();
        }).catch(function () {}); // saveRoute leaves the visible retry action
    }
    function exportGpx() { _saveThenDownload(function(id) { return '/api/simulator/routes/' + id + '/gpx'; }); }
    function exportPace(fmt) { _saveThenDownload(function(id) { return '/api/simulator/routes/' + id + '/pace-export?format=' + encodeURIComponent(fmt || 'gpx'); }); }
    // refocus (Escape): a menu that held the focus gives it back to its own button (closed, its items cannot keep it)
    function closeMenus(refocus) {
        document.querySelectorAll('#simulator-root details.relative[open]').forEach(function (d) {
            var held = d.contains(document.activeElement), button = d.querySelector('summary');
            d.removeAttribute('open');
            if (refocus && held && button) { try { button.focus({ preventScroll: true }); } catch (e) {} }
        });
    }
    function printPlan() { _saveThenOpen(function(id) { return '/simulator/routes/' + id + '/print'; }); }

    // ── START / OBJECTIVE / PASSAGE ──
    function setTarget(h, m, own) {
        objectiveSet = own !== false;  // set by him, unless « Revenir à l'estimation »
        h = parseInt(h, 10) || 0; m = parseInt(m, 10) || 0; if (m > 59) m = 59;
        document.getElementById('target-h').value = h; document.getElementById('target-m').value = pad2(m);
        if (heroOpen()) heroPrev = { h: h, m: m };  // committed while the editor is open: a later OK or Escape compares with this one
        recalc(); scheduleSave();
    }
    function resetTarget() { var h = Math.floor(predictedTotalS / 3600), m = Math.round((predictedTotalS % 3600) / 60); if (m === 60) { h += 1; m = 0; } setTarget(h, m, false); }
    function setStartTime(v) { if (!v || !/^\d{2}:\d{2}$/.test(v)) return; startVal = v; var el = document.getElementById('start-time'); if (el) el.value = v; updateMeta(); recalc(); scheduleSave(); }
    function setPassage(cpIndex, km, clock) { if (!clock || !/^\d{2}:\d{2}$/.test(clock)) return; var cp = checkpoints[cpIndex]; liveAnchor = { anchor_km: km, anchor_clock: clock, anchor_name: cp ? cp.name : ('km ' + km) }; recalc(); persistLive(); }
    function clearPassage() { liveAnchor = null; recalc(); persistLive(); }
    function persistLive() { if (!currentRouteId) return; var b = new URLSearchParams(); if (liveAnchor) { b.append('anchor_km', liveAnchor.anchor_km); b.append('anchor_clock', liveAnchor.anchor_clock); b.append('anchor_name', liveAnchor.anchor_name || ''); } fetch('/api/simulator/routes/' + currentRouteId + '/live', { method: 'POST', body: b }).catch(function () {}); }

    // ── WEATHER: per point in the rows, the heat under the arrival, the refresh in Réglages ──
    function renderHeat() {
        var el = document.getElementById('heat-line'); if (!el) return;
        var p = Math.round((currentHeatFactor - 1) * 100), on = !!raceDate && p >= 3;
        el.textContent = on ? 'Chaleur prévue : +' + p + ' % sur ton temps' : '';
        el.classList.toggle('hidden', !on);
    }
    function wxBlock(text, canRefresh) {
        var w = document.getElementById('wx-when'), b = document.getElementById('wx-refresh');
        if (w) w.textContent = text;
        if (b) { b.classList.toggle('hidden', !canRefresh); b.disabled = false; }
    }
    function renderWeather(w) {
        if (!w) return;
        if (w.error) { wxBlock('Météo indisponible pour l\'instant.', true); return; }
        currentWeather = w; currentHeatFactor = w.heat_factor || 1.0; currentHourly = w.hourly || null; hourlySaved = false;
        renderHeat();
        if (w.source === 'prevision') {
            var when = '';
            if (w.fetched_at) { var dt = new Date(w.fetched_at * 1000); when = ' du ' + dt.getDate() + ' ' + FR_MO[dt.getMonth()] + ' à ' + fmtClock(dt.getHours() * 3600 + dt.getMinutes() * 60); }
            wxBlock('Prévision' + when + '.', true);
        } else {
            wxBlock('Prévision disponible 16 jours avant la course.', false);
        }
    }
    var weatherInFlight = false;
    // fetches the forecast for the race date (recalculates and saves once back); a date changed meanwhile fetches again
    function fetchWeather() {
        var d = raceDate; if (!d || !routeCoords.length || weatherInFlight) return;
        weatherInFlight = true;
        var b = new URLSearchParams(); b.append('lat', routeCoords[0][0]); b.append('lon', routeCoords[0][1]); b.append('date', d);
        var pts = checkpoints.map(function (cp) { var c = findCoordAtKm(cp.distance_km); return c ? [c[0], c[1], cp.distance_km] : null; }).filter(Boolean);
        var last = routeCoords[routeCoords.length - 1]; pts.push([last[0], last[1], last[2]]); b.append('points_json', JSON.stringify(pts));
        var rb = document.getElementById('wx-refresh'); if (rb) rb.disabled = true;
        var ww = document.getElementById('wx-when'); if (ww) ww.textContent = 'Mise à jour de la météo…';
        var done = function (w) { weatherInFlight = false; if (gone) return; if (raceDate !== d) { fetchWeather(); return; } renderWeather(w); recalc(); scheduleSave(); };
        fetch('/api/simulator/weather', { method: 'POST', body: b }).then(function(r) { return r.json(); }).then(done).catch(function() { done({ error: 'météo indisponible' }); });
    }
    function weatherStale(w) { var d = raceDate; if (!d) return false; if (!w || w.date !== d || !w.fetched_at) return true; return (Date.now() / 1000 - w.fetched_at) > ((w.source === 'prevision') ? 3 * 3600 : 24 * 3600); }
    function maybeFetchWeather() { if (weatherStale(currentWeather)) fetchWeather(); }
    var lastDate = raceDate;
    // dates in French whatever the browser's language: « sam. 17 oct. » (the same text as the server's first render)
    var FR_WD = ['dim.', 'lun.', 'mar.', 'mer.', 'jeu.', 'ven.', 'sam.'], FR_MO = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
    function isoDate(iso, plusDays) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); return m ? new Date(+m[1], +m[2] - 1, +m[3] + (plusDays || 0)) : null; }
    function frDateLabel(iso) { var d = isoDate(iso); if (!d) return ''; var t = FR_WD[d.getDay()] + ' ' + d.getDate() + ' ' + FR_MO[d.getMonth()]; return d.getFullYear() === new Date().getFullYear() ? t : t + ' ' + d.getFullYear(); }
    function dayLabel(n, withDate) {
        var d = raceDate ? isoDate(raceDate, n) : null;
        if (d) return withDate ? FR_WD[d.getDay()] + ' ' + d.getDate() + ' ' + FR_MO[d.getMonth()] : FR_WD[d.getDay()];
        return 'jour ' + (n + 1);
    }
    function labelDays() {
        document.querySelectorAll('#plan-table [data-day]').forEach(function (row) {
            var n = parseInt(row.getAttribute('data-day'), 10) || 0, el = row.querySelector('[data-day-label]'); if (!el) return;
            el.textContent = dayLabel(n, true);
        });
        if (raceDate) document.querySelectorAll('#plan-table [data-day-of]').forEach(function (el) { el.textContent = dayLabel(parseInt(el.getAttribute('data-day-of'), 10) || 0, false); });
    }
    // the title and the meta line are plain text: they follow what « Nom, date et départ » saved
    function updateMeta() {
        var h1 = document.getElementById('race-name'); if (h1) h1.textContent = raceName || 'Ma course';
        var md = document.getElementById('meta-date'), ms = document.getElementById('meta-start');
        if (md) md.textContent = frDateLabel(raceDate);
        if (ms) ms.textContent = startVal;
        var when = document.getElementById('meta-when'), pill = document.getElementById('date-pill'), wb = document.getElementById('wx-block');
        if (when) when.classList.toggle('hidden', !raceDate);
        if (pill) pill.classList.toggle('hidden', !!raceDate);
        if (wb) wb.classList.toggle('hidden', !raceDate);
        try { document.title = (raceName || 'Ma course') + ' — PaceForge'; } catch (e) {}
    }
    function onConditionsChange() {
        var d = raceDate;
        updateMeta();
        if (d !== lastDate) {
            // the old date's weather no longer applies; the new one comes back with its own recalculation
            lastDate = d; currentWeather = null; currentHourly = null; currentHeatFactor = 1.0; renderHeat();
            if (d) fetchWeather();
        }
        recalc(); scheduleSave();
    }
    // ── « Nom, date et départ »: the one place to edit them ──
    function raceFields() { return { n: document.getElementById('save-name'), d: document.getElementById('race-date'), t: document.getElementById('start-time'), err: document.getElementById('race-err') }; }
    function openRaceSheet() {
        closeMenus();
        var sh = document.getElementById('race-sheet'), f = raceFields(); if (!sh) return;
        if (f.n) f.n.value = raceName;
        if (f.d) f.d.value = raceDate;
        if (f.t) f.t.value = startVal;
        if (f.err) f.err.classList.add('hidden');
        showSheet(sh);
        if (!isCompact()) setTimeout(function () { var el = raceDate ? f.n : f.d; if (el) { try { el.focus(); } catch (e) {} } }, 40);
    }
    function closeRaceSheet() {
        var sh = document.getElementById('race-sheet'), f = raceFields(); if (!sh || sh.classList.contains('hidden')) return;
        hideSheet(sh);
        // not saved: the fields go back to what is
        if (f.n) f.n.value = raceName;
        if (f.d) f.d.value = raceDate;
        if (f.t) f.t.value = startVal;
    }
    function saveRaceSheet() {
        var f = raceFields(), c = parseClock(f.t ? f.t.value : '');
        if (c === null) { if (f.err) f.err.classList.remove('hidden'); if (f.t) { try { f.t.focus(); } catch (e) {} } return; }
        var nm = ((f.n && f.n.value) || '').trim() || raceName, dt = (f.d && f.d.value) || '', st = fmtClock(c);
        var nameChanged = nm !== raceName, dateChanged = dt !== raceDate, startChanged = st !== startVal;
        raceName = nm; raceDate = dt; startVal = st;
        if (f.n) f.n.value = nm;
        if (f.t) f.t.value = st;
        hideSheet(document.getElementById('race-sheet'));
        updateMeta();
        if (dateChanged) onConditionsChange();  // labels, weather, recalculation, save
        else if (startChanged) { recalc(); scheduleSave(); }
        else if (nameChanged) onNameChange();
    }

    // ── HERO: one number (the objective, or the estimate), the arrival, the verdict ──
    function updateHero() {
        // no objective but pinned times: the hero is where the pinned plan finishes
        var real = hasRealTarget(), pins = (!real && planData && planData.pins > 0 && planData.plan_total_s) ? planData.pins : 0;
        var total = real ? currentTargetS() : pins ? planData.plan_total_s : predictedTotalS;
        var t = document.getElementById('hero-num'); if (t) t.textContent = fmtHM(total);
        var lab = document.getElementById('hero-label'); if (lab) lab.textContent = real ? 'Temps visé' : pins ? 'Avec tes heures fixées' : 'Estimation';
        var hb = document.getElementById('hero-time'); if (hb) hb.setAttribute('aria-label', real ? 'Modifier le temps visé : ' + fmtHM(total) : 'Fixer un temps visé (' + (pins ? 'avec tes heures fixées' : 'estimation') + ' ' + fmtHM(total) + ')');
        var rs = document.getElementById('obj-reset');
        if (rs) { if (!real && rs.contains(document.activeElement)) { try { document.getElementById('target-h').focus({ preventScroll: true }); } catch (e) {} } rs.classList.toggle('hidden', !real); }
        var eb = document.querySelector('#obj-est-line b'); if (eb) eb.textContent = fmtHM(predictedTotalS);  // the same estimate as the tick and the reset
        // arrival: always the objective's (Cible's) finish; the plan shown only moves the list and the profile
        var arr = document.getElementById('hero-arrival');
        var finAbs = planData && planData.points.length ? planData.points[planData.points.length - 1].clock_s : null;
        if (arr) {
            if (finAbs !== null && finAbs !== undefined) {
                var n = Math.floor(finAbs / 86400) - Math.floor(startOffset() / 86400);
                arr.textContent = (n > 0 || raceDate ? dayLabel(n, false) + ' ' : '') + fmtClock(finAbs);
            } else { arr.textContent = '—'; }
        }
        // the one warning worth a badge: a cutoff that falls before the planned passage (no word on the objective vs the estimate: owner, 2026-10-09)
        var v = document.getElementById('hero-verdict');
        if (v) {
            var late = planData && planData.points.some(function (p) { return p.cutoff_margin_s !== null && p.cutoff_margin_s !== undefined && p.cutoff_margin_s < 0; });
            v.innerHTML = late ? '<span class="pf-pill pf-pill-bad"><span class="pf-dot"></span>Barrière dépassée</span>' : '';
            v.title = late ? 'Au moins une barrière horaire tombe avant ton passage prévu' : '';
        }
        updateOwn(real, pins);
    }
    // ── « REVENIR AUX ESTIMATIONS »: what he set in place of an estimate, read as the server reads it
    // (simulator.own_values), the same words (simulator.reset_sentence), put back in one request ──
    var OWN_LABELS = [['objective', 'Temps visé'], ['pins', 'heures fixées'], ['stops', 'arrêts'], ['scenarios', 'plans de rechange'], ['hr_cap', 'plafond cardio']], OWN_PLURAL = { pins: 1, stops: 1, scenarios: 1 };
    function fieldVal(sel) { var el = root.querySelector(sel); return el ? String(el.value || '') : ''; }
    function ownValues() {
        var set = function (v) { return v !== null && v !== undefined; };
        var found = {
            objective: hasRealTarget(),
            pins: checkpoints.some(function (cp) { return set(cp.target_s); }),
            stops: (parseInt(fieldVal('#stop-min'), 10) || 0) > 0 || checkpoints.some(function (cp) { return set(cp.stop_s); }),
            scenarios: fieldVal('input[name="scenario_fast_pct"]') !== '' || fieldVal('input[name="scenario_safe_pct"]') !== '' || fieldVal('[data-switch-select]') !== '',
            hr_cap: fieldVal('input[name="hr_cap_climb"]') !== ''
        };
        return OWN_LABELS.filter(function (o) { return found[o[0]]; }).map(function (o) { return o[0]; });
    }
    function resetSentence(keys) {
        var words = OWN_LABELS.filter(function (o) { return keys.indexOf(o[0]) >= 0; }).map(function (o) { return o[1]; });
        if (!words.length) return '';
        var text = words.length === 1 ? words[0] : words.slice(0, -1).join(', ') + ' et ' + words[words.length - 1];
        var plural = words.length > 1 || !!OWN_PLURAL[keys[0]];
        return text.charAt(0).toUpperCase() + text.slice(1) + (plural ? ' reviennent aux estimations.' : ' revient à l\'estimation.');
    }
    function updateOwn(real, pins) {
        var keys = ownValues(), hero = document.getElementById('own-reset-hero'), menuItem = document.getElementById('own-reset-menu'), what = document.getElementById('reset-what');
        if (hero) hero.classList.toggle('hidden', !(real || pins || keys.indexOf('pins') >= 0));
        if (menuItem) menuItem.classList.toggle('hidden', !keys.length);
        if (what && !resetBusy) what.textContent = resetSentence(keys);
        return keys;
    }
    var resetBusy = false;
    function openReset() {
        closeMenus(); heroClose(true);
        var sh = document.getElementById('reset-sheet'); if (!sh || !updateOwn(hasRealTarget(), 0).length) return;
        showSheet(sh);
    }
    function closeReset() { var sh = document.getElementById('reset-sheet'); if (sh) hideSheet(sh); }
    // the plan as the server now has it: no objective, no pinned time, no stop of his own, the settings automatic
    function applyEstimates() {
        objectiveSet = false; fieldToEstimate();
        checkpoints.forEach(function (cp) { cp.target_s = null; cp.stop_s = null; });
        ['#stop-min', 'input[name="scenario_fast_pct"]', 'input[name="scenario_safe_pct"]', 'input[name="hr_cap_climb"]'].forEach(function (sel) { var el = root.querySelector(sel); if (el) { el.value = ''; el.defaultValue = ''; } });
        var sw = root.querySelector('[data-switch-select]'); if (sw) { sw.setAttribute('data-value', ''); sw.selectedIndex = 0; }
    }
    function doReset(form) {
        if (resetBusy || !currentRouteId) return;
        resetBusy = true;
        var btn = form.querySelector('[type=submit]'); if (btn) btn.disabled = true;
        var done = function () { resetBusy = false; if (btn) btn.disabled = false; };
        // what he changed just before is saved first: a save after the reset cannot bring it back
        flushSave().then(function () {
            return fetch('/api/simulator/routes/' + currentRouteId + '/reset', { method: 'POST', headers: { Accept: 'application/json' } });
        }).then(function (r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            done(); applyEstimates(); closeReset(); refreshSheet(); planVersion++;
            recalc(); updateHero();
            toast('Ton plan est revenu aux estimations.');
        }).catch(function () { done(); toast('Pas pu revenir aux estimations : réessaie.'); });
    }
    function toggleDetail(ci) { openDetail(ci); }
    function openDetail(ci, keep) {
        openCp = (openCp === ci && !keep) ? null : ci;
        applyDetail(); drawOverlays();
        var row = openCp !== null ? document.querySelector('#plan-table [data-row][data-key="' + openCp + '"]') : null;
        if (row) {
            var a = parseFloat(row.getAttribute('data-start-km')), b = parseFloat(row.getAttribute('data-end-km'));
            if (b > a) highlightSection(a, b);
            if (keep) { var r = row.getBoundingClientRect(); if (r.top < 70 || r.bottom > window.innerHeight - 90) row.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
        } else { highlightSection(null, null); }
    }
    function applyDetail() {
        var found = false;
        document.querySelectorAll('#plan-table [data-detail]').forEach(function (det) {
            var on = parseInt(det.getAttribute('data-detail'), 10) === openCp, row = det.closest('[data-row]'); if (on) found = true;
            det.classList.toggle('hidden', !on);
            if (row) { row.classList.toggle('is-open', on); var h = row.querySelector('.pf-prow-head'); if (h) h.setAttribute('aria-expanded', on ? 'true' : 'false'); }
        });
        if (!found) openCp = null;
    }
    function applyPhoneState() {
        var t = document.getElementById('plan-table'); if (!t) return;
        // no point yet: the empty state carries the add button, the link under the list steps aside
        var add = document.getElementById('add-pt'); if (add) add.classList.toggle('hidden', !!document.querySelector('#passage-times-result [data-empty-state]'));
        applyDetail();
    }
    // ── SHEETS, SHARE, TOOLS ──
    var sheetOpeners = new WeakMap();
    // a disclosure's summary takes the focus too (« Autres formats »), what a closed one holds does not (it may keep
    // a layout box, content-visibility hidden): Tab never leaves an open sheet
    function sheetFocusables(sh) {
        return Array.from(sh.querySelectorAll('button, [href], input, select, textarea, summary, [tabindex]:not([tabindex="-1"])'))
            .filter(function (el) {
                var fold = el.closest('details');
                if (fold && !fold.open && !(el.tagName === 'SUMMARY' && el.parentElement === fold)) return false;
                return !el.disabled && el.offsetParent !== null && (!el.checkVisibility || el.checkVisibility());
            });
    }
    // what had the focus before a sheet opened; an item of the closed « … » menu gives way to the menu's own button
    function openerOf(el) {
        var menu = el && el.closest && el.closest('details');
        return menu && !menu.open && menu.querySelector('summary') ? menu.querySelector('summary') : el;
    }
    function showSheet(sh) {
        if (sh.classList.contains('hidden')) sheetOpeners.set(sh, openerOf(document.activeElement));
        sh.classList.remove('hidden');
        var first = sheetFocusables(sh)[0]; if (first) first.focus({ preventScroll: true });
    }
    function hideSheet(sh) {
        if (sh.classList.contains('hidden')) return;
        var opener = openerOf(sheetOpeners.get(sh)), restore = sh.contains(document.activeElement);
        sh.classList.add('hidden');
        if (restore && opener && document.body.contains(opener)) opener.focus({ preventScroll: true });
    }
    function trapSheetTab(ev) {
        var sh = ['cp-sheet', 'export-sheet', 'race-sheet', 'settings-sheet', 'reset-sheet'].map(function (id) { return document.getElementById(id); })
            .find(function (el) { return el && !el.classList.contains('hidden'); });
        if (!sh) return false;
        var f = sheetFocusables(sh), first = f[0], last = f[f.length - 1], ae = document.activeElement;
        if (!first) { ev.preventDefault(); return true; }
        if (!sh.contains(ae) || (!ev.shiftKey && ae === last)) { ev.preventDefault(); first.focus(); }
        else if (ev.shiftKey && ae === first) { ev.preventDefault(); last.focus(); }
        return true;
    }
    function openExport() { closeMenus(); var sh = document.getElementById('export-sheet'); if (!sh) return; showSheet(sh); setTimeout(function () { var b = sh.querySelector('.pf-tool'); if (b) b.focus(); }, 30); }
    function closeExport() { var sh = document.getElementById('export-sheet'); if (sh) hideSheet(sh); }
    function openSettings() { closeMenus(); var sh = document.getElementById('settings-sheet'); if (!sh) return; showSheet(sh); }
    function closeSettings() { var sh = document.getElementById('settings-sheet'); if (sh) hideSheet(sh); }
    function toast(msg) { if (window.pfToast) window.pfToast(msg); }  // the app's one toast (app.js): one element, one timer
    // the passage times as plain text, for the crew (share sheet on the phone, clipboard elsewhere)
    function planText() {
        var name = (raceName || '').trim() || 'Ma course', lines = [];
        lines.push(name + ' · ' + (hasRealTarget() ? 'temps visé ' + fmtHM(currentTargetS()) : 'estimation ' + fmtHM(predictedTotalS)));
        lines.push('Départ ' + (raceDate ? dayLabel(0, true) + ' ' : '') + startVal);
        var lastDay = 0, eff = effScn();
        document.querySelectorAll('#plan-table [data-row]').forEach(function (r) {
            var clk = r.querySelector(eff === 'safe' ? '[data-safe]' : eff === 'fast' ? '[data-fast]' : '[data-cible-text]') || r.querySelector('[data-cible-text]');
            var n = r.querySelector('[data-name-text]'), km = r.querySelector('[data-km-text]'), abs = parseInt(r.getAttribute('data-clock'), 10) || 0, day = Math.floor(abs / 86400) - Math.floor(startOffset() / 86400);
            if (day > lastDay) { lines.push('— ' + dayLabel(day, true) + ' —'); lastDay = day; }
            lines.push((clk ? clk.textContent.trim() : '') + '  ' + (n ? n.textContent.trim() : 'Arrivée') + (km ? ' (km ' + km.textContent.trim() + ')' : ''));
        });
        return lines.join('\n');
    }
    function sharePlan() {
        closeMenus();
        var text = planText(), title = (raceName || 'Plan de course').trim();
        if (navigator.share && isCompact()) { navigator.share({ title: title, text: text }).catch(function () {}); return; }
        var done = function () { toast('Heures de passage copiées : colle-les à ton assistance.'); };
        if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text) && done(); });
        else if (fallbackCopy(text)) done();
    }
    function fallbackCopy(text) { try { var ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta); ta.select(); var ok = document.execCommand('copy'); ta.remove(); return ok; } catch (e) { return false; } }
    function showMap() { toggleMap(true); }
    function openTool(id) { closeMenus(); if (id === 'advanced') { openSettings(); return; } var el = document.getElementById(id); if (!el) return; setTimeout(function () { el.scrollIntoView({ block: 'start', behavior: 'smooth' }); }, 30); }
    // a late answer (the weather) or timer of a plan left must neither draw nor save: the page may hold another race
    function cleanup() { gone = true; recalcSeq++; [recalcTimer, saveTimer, pendingTimer].forEach(clearTimeout); if (recalcCtl) { try { recalcCtl.abort(); } catch (e) {} } if (listeners) listeners.abort(); document.removeEventListener('visibilitychange', backgroundSave); window.removeEventListener('pagehide', flushOnHide); if (window.paceforgeBeforeLeave === flushSave) delete window.paceforgeBeforeLeave; if (map) { try { map.remove(); } catch(e) {} map = null; } if (prof.ro) { try { prof.ro.disconnect(); } catch(e) {} prof.ro = null; } prof.svg = null; hoverMarker = null; cpMarkerEls = []; }

    // ── INIT ──
    listen(window, 'error', function (ev) { try { if (!ev.filename || ev.filename.indexOf(location.origin) !== 0 || /Script error|ResizeObserver/.test(ev.message || '')) return; console.error('Plan page error: ' + ev.message + ' (' + ev.filename + ':' + ev.lineno + ')'); var el = document.getElementById('page-error'); if (el) { el.textContent = 'Un problème est survenu sur cette page. Recharge-la.'; el.classList.remove('hidden'); } } catch (e) {} });
    try { var wpts = readJson(root, 'plan-waypoints'); if (wpts && wpts.length) checkpoints = wpts; } catch(e) {}
    try { var sw = readJson(root, 'plan-weather'); if (sw) renderWeather(sw); } catch(e) {}
    updateMeta();
    try { initChart(); } catch (e) { console.error('profile init failed', e); }
    listen(document, 'pointerdown', function (ev) {
        var t = ev.target;
        if (!(t.closest && t.closest('#elevChart'))) { if (ev.pointerType === 'touch') { hideCross(); highlightRow(null); } }
        document.querySelectorAll('#simulator-root details.relative[open]').forEach(function (d) { if (!d.contains(t)) d.removeAttribute('open'); });
    });
    // the … menu closes once an item is chosen (after the click, so a file picker still opens)
    var menu = document.querySelector('#plan-more .pf-menu');
    if (menu) menu.addEventListener('click', function (ev) { if (ev.target.closest && ev.target.closest('button, label')) setTimeout(closeMenus, 0); });
    listen(document, 'keydown', function (ev) {
        if (ev.key === 'Tab' && trapSheetTab(ev)) return;
        if (ev.key === 'Tab' && mapOpen()) { trapMapTab(ev); return; }
        if (ev.key !== 'Escape') return;
        // the objective editor closes from any of its controls (inputs, slider, estimate line, « Plan affiché »)
        if (heroOpen()) { ev.preventDefault(); heroClose(false, true); }
        closeMenus(true); closeSheet(); closeExport(); closeRaceSheet(); closeSettings(); closeReset();
        if (mapOpen()) toggleMap(false);
    });
    var rsT = null, wasCompact = isCompact();
    listen(window, 'resize', function () { if (rsT) clearTimeout(rsT); rsT = setTimeout(function () { if (isCompact() !== wasCompact) { wasCompact = isCompact(); applyPhoneState(); } }, 150); });
    // the buttons of the page and of the passages (data-sim: what they do, data-sim-arg: with what), the inputs that
    // recalculate, the GPX picker, the settings forms (they recalculate once htmx has posted them)
    var ACTIONS = {
        openRaceSheet: openRaceSheet, closeRaceSheet: closeRaceSheet, saveRaceSheet: saveRaceSheet,
        openExport: openExport, closeExport: closeExport, exportGpx: exportGpx,
        exportPace: function (fmt) { exportPace(fmt); },
        sharePlan: sharePlan, printPlan: printPlan, openTool: function (id) { openTool(id); },
        routeTab: function (tab) { if (window.switchRouteTab) window.switchRouteTab(tab); },
        heroEdit: heroEdit, heroOk: function () { heroClose(true, true); }, resetTarget: function () { resetTarget(); },
        showMap: showMap, closeMap: function () { toggleMap(false); }, reopenMap: reopenMap,
        recalc: recalc, openAddSheet: openAddSheet, closeSheet: closeSheet, closeSettings: closeSettings, closeReset: closeReset,
        fetchWeather: fetchWeather, clearPassage: clearPassage, retrySave: function () { saveRoute().catch(function () {}); },
        openSheet: function (i) { openSheet(parseInt(i, 10)); }, flyToCp: function (i) { flyToCp(parseInt(i, 10)); }
    };
    root.addEventListener('click', function (ev) {
        var el = ev.target.closest && ev.target.closest('[data-sim]'); if (!el || !root.contains(el)) return;
        var act = ACTIONS[el.getAttribute('data-sim')]; if (act) act(el.getAttribute('data-sim-arg'));
    });
    // « Revenir aux estimations »: plain forms (they post without the script); here the beside-the-hero and menu ones ask
    // first, the confirmation's resets and redraws in place
    root.addEventListener('submit', function (ev) {
        var f = ev.target, mode = f.getAttribute && f.getAttribute('data-reset'); if (!mode) return;
        ev.preventDefault();
        if (mode === 'ask') openReset(); else doReset(f);
    });
    root.addEventListener('change', function (ev) {
        var el = ev.target;
        if (el.matches && el.matches('[data-sim-submit]') && el.form) el.form.requestSubmit();  // « Remplacer la trace GPX »
        else if (el.id === 'stop-min') { recalc(); scheduleSave(); }
    });
    var slider = document.getElementById('obj-slider');
    if (slider) {
        slider.addEventListener('input', function () { previewObjective(this.value); });
        slider.addEventListener('change', function () { commitObjective(this.value); });
    }
    root.addEventListener('htmx:afterRequest', function (ev) { if (ev.target.matches && ev.target.matches('form[data-recalc-after]')) recalc(); });
    root.addEventListener('htmx:validation:halted', function (ev) { if (ev.target.matches && ev.target.matches('form[data-recalc-after]')) ev.target.reportValidity(); });
    var ptr = document.getElementById('passage-times-result');
    ptr.addEventListener('keydown', function (ev) { if (ev.target.tagName === 'INPUT') { typingEl = ev.target; typingAt = Date.now(); } }, true);
    ptr.addEventListener('change', function (ev) { var el = ev.target; if (el.tagName === 'INPUT') { try { el.defaultValue = el.value; } catch (e) {} if (typingEl === el) typingEl = null; } }, true);
    // a row opens in place (one at a time): the leg, the facts, and the point's two actions
    function rowHeadToggle(head) { var row = head.closest('[data-row]'); if (!row) return; hideCross(); openDetail(parseInt(row.getAttribute('data-key'), 10)); }
    ptr.addEventListener('click', function (ev) {
        var head = ev.target.closest && ev.target.closest('.pf-prow-head'); if (!head) return;
        rowHeadToggle(head);
    });
    ptr.addEventListener('keydown', function (ev) {
        var head = ev.target.classList && ev.target.classList.contains('pf-prow-head') ? ev.target : null; if (!head) return;
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); rowHeadToggle(head); }
    });
    var he = document.getElementById('hero-edit');
    if (he) {
        he.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); heroClose(true, true); } });  // Escape: the page's handler
        // the slider, the estimate line and « Plan affiché » belong to the same edit: moving between them keeps it open
        var op = document.getElementById('obj-panel');
        var inEditor = function (t) { return !!t && t.nodeType === 1 && (he.contains(t) || (op && op.contains(t)) || !!(t.closest && t.closest('#hero-time'))); };
        // a press elsewhere closes the editor on the click that follows, once that click has done its own job:
        // closing on the press itself moved the page up under the pointer and the click landed somewhere else
        var pressing = false;
        listen(document, 'pointerdown', function () { pressing = heroOpen(); }, true);
        listen(document, 'pointerup', function () { setTimeout(function () { pressing = false; }, 0); }, true);
        listen(document, 'pointercancel', function () { pressing = false; }, true);
        listen(document, 'click', function (ev) { if (!heroOpen() || inEditor(ev.target)) return; heroClose(true); });
        // the keyboard: tabbing out of the editor closes it (a press is left to its click, above)
        // (focus that simply drops to the page, as when « Revenir à l'estimation » hides itself, is not leaving)
        var maybeClose = function () { setTimeout(function () { var ae = document.activeElement; if (pressing || !heroOpen() || !ae || ae === document.body || inEditor(ae)) return; heroClose(true); }, 0); };
        he.addEventListener('focusout', maybeClose);
        if (op) op.addEventListener('focusout', maybeClose);
    }
    var st = document.getElementById('start-time');
    if (st) st.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); saveRaceSheet(); } });
    ['save-name', 'race-date'].forEach(function (id) { var el = document.getElementById(id); if (el) el.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); saveRaceSheet(); } }); });
    if (document.getElementById('plan-data')) { afterTable(); updateHero(); } else { recalc(); }
    maybeFetchWeather();
    window._sim = { reopenMap: reopenMap, planVersionOf: function () { return planVersion; }, flyToCp: flyToCp, setTerrain3d: setTerrain3d, saveRoute: saveRoute, addCheckpoint: addCheckpoint, removeCheckpoint: removeCheckpoint, confirmRemove: confirmRemove, editCheckpointName: editCheckpointName, editCheckpointKm: editCheckpointKm, editCheckpointMeta: editCheckpointMeta, exportPace: exportPace, recalc: recalc, scheduleSave: scheduleSave, onNameChange: onNameChange, onConditionsChange: onConditionsChange, fetchWeather: fetchWeather, renderWeather: renderWeather, setTarget: setTarget, resetTarget: resetTarget, setStartTime: setStartTime, previewObjective: previewObjective, commitObjective: commitObjective, heroEdit: heroEdit, heroClose: heroClose, toggleDetail: toggleDetail, openSheet: openSheet, closeSheet: closeSheet, openAddSheet: openAddSheet, openDetail: openDetail, openExport: openExport, closeExport: closeExport, openRaceSheet: openRaceSheet, closeRaceSheet: closeRaceSheet, saveRaceSheet: saveRaceSheet, openSettings: openSettings, closeSettings: closeSettings, openReset: openReset, closeReset: closeReset, ownValues: ownValues, resetSentence: resetSentence, sharePlan: sharePlan, showMap: showMap, openTool: openTool, toggleMap: toggleMap, exportGpx: exportGpx, printPlan: printPlan, setPassage: setPassage, clearPassage: clearPassage, _cleanup: cleanup };
    setStatus('saved');
}

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
    document.addEventListener('htmx:afterSettle', boot);
})();
