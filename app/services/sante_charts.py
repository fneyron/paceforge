"""Santé's larger charts (owner, 2026-12-18: « quand je dis graphique je pense à des radars, nuages, courbes de
points, barres »): geometry only, drawn by partials/sante_charts.html on the --pf-* tokens.

- `radar`: today's signals, each in % of the athlete's own usual value (the same numbers as the rings and the
  nightly index: sante_score's per-signal scores, the Sommeil and Entraînement dials), never a new score;
- `profile_radar`: Forces et faiblesses (athlete_profile), each quality's verdict on three levels against its
  published reference; a quality not measured has no point;
- `sleep_hrv`: one point per night, asleep time against the night's RMSSD (30 nights). A description, not a
  causal claim: sleep and HRV move together on average (Sammito 2024; BASES 2023), with large day-to-day scatter;
- `weeks`: the 12 last weeks' moving time, split easy / intense at 80 % of the maximal HR (Z4 and Z5, the same
  bounds as Zones de FC), the intensity distribution of endurance athletes (Seiler 2010; Stöggl & Sperlich 2014).
Every constant marked (H) is PaceForge's.
"""
import math
from datetime import date, timedelta

from app.services import nights as nt
from app.services import viz

RADAR_SIZE = 300  # the SVG's own units: the chart scales to its card
RADAR_R = 92  # (H) room for the axis names around the plot
RADAR_MAX = 1.5  # (H) the Récupération radar's edge: 150 % of the usual value (Entraînement can pass 100 %)
INTENSE = 0.80  # Z4 and Z5 start at 80 % of the maximal HR (heart_rate_reference, the five-zone model)
WEEKS = 12
NIGHTS = 30


def _point(i: int, n: int, v: float, r: float = RADAR_R) -> tuple[float, float]:
    c = RADAR_SIZE / 2
    a = 2 * math.pi * i / n
    return round(c + r * v * math.sin(a), 1), round(c - r * v * math.cos(a), 1)


def _poly(n: int, values) -> str:
    return " ".join(f"{x},{y}" for x, y in (_point(i, n, v) for i, v in enumerate(values)))


def _radar(axes: list[dict], rings: list[float], refs: list[dict], top: float) -> dict:
    """axes: [{label, v (0..top or None), value (its words), tone}]; rings: the grid's levels; refs: dashed
    polygons [{level, cls}] at a constant level."""
    n = len(axes)
    out = []
    for i, a in enumerate(axes):
        lx, ly = _point(i, n, 1.0, RADAR_R + 22)
        anchor = "middle" if abs(lx - RADAR_SIZE / 2) < 8 else ("start" if lx > RADAR_SIZE / 2 else "end")
        v = None if a["v"] is None else min(a["v"], top) / top
        out.append({**a, "x": lx, "y": ly + (4 if abs(ly - RADAR_SIZE / 2) < 40 else 0) - (6 if ly < 60 else 0),
                    "anchor": anchor, "spoke": _point(i, n, 1.0),
                    "dot": _point(i, n, v) if v is not None else None, "v01": v})
    shown = [a["v01"] if a["v01"] is not None else 0.0 for a in out]
    return {"W": RADAR_SIZE, "axes": out, "grid": [_poly(n, [k] * n) for k in rings],
            "refs": [{**r, "points": _poly(n, [r["level"] / top] * n)} for r in refs],
            "shape": _poly(n, shown), "n": n,
            "aria": " ; ".join(f"{a['label']} : {a['value'] or 'pas de mesure'}" for a in axes)}


def radar(page: dict) -> dict | None:
    """Ce matin: VFC and FC de nuit (sante_score's per-signal score: 100 at or past the usual level, 70 at the
    day's threshold), Sommeil (the dial: % of the 8-h reference) and Entraînement (the dial: % of the usual week).
    None with fewer than three of them."""
    score = page.get("score") or {}
    parts = {p["key"]: p for p in score.get("parts") or []}
    dials = {d["key"]: d for d in page.get("dials") or []}
    axes = []
    for key, label in (("hrv", "VFC"), ("hr", "FC de nuit")):
        p = parts.get(key)
        v = p["s"] if p and p.get("s") is not None else None
        axes.append({"label": label, "v": v, "value": f"{round(100 * v)} %" if v is not None else None,
                     "tone": "warn" if v is not None and v < 0.7 else "ok"})
    for key, label in (("sommeil", "Sommeil"), ("entrainement", "Charge")):
        d = dials.get(key)  # a percentage only (without a usual week, Entraînement prints a duration: no point)
        v = int(d["value"]) / 100 if d and d.get("unit") == "%" and str(d["value"]).isdigit() else None
        axes.append({"label": label, "v": v, "value": f"{round(100 * v)} %" if v is not None else None,
                     "tone": "accent" if key == "entrainement" else "ok"})
    if sum(a["v"] is not None for a in axes) < 3:
        return None
    return _radar(axes, [k / RADAR_MAX for k in (0.5, 1.0, 1.5)],
                  [{"level": 1.0, "cls": "is-usual", "label": "ton habituel"},
                   {"level": 0.7, "cls": "is-alert", "label": "seuil 70"}], RADAR_MAX)


LEVEL = {"force": 1.0, "moyenne": 2 / 3, "faiblesse": 1 / 3}
SHORT = {"vitesse": "Vitesse", "durabilite": "Endurance", "regularite": "Régularité", "lactate": "Lactate"}


def profile_radar(profile) -> dict | None:
    """Forces et faiblesses on three levels (faiblesse, moyenne, force), the published reference's « moyenne » ring
    dashed; None under three measured qualities."""
    qualities = list(profile.qualities) if profile else []
    if sum(1 for q in qualities if q.verdict) < 3:  # one or two points draw a line, not a shape
        return None
    axes = [{"label": SHORT.get(q.key, q.name), "v": LEVEL.get(q.verdict) if q.verdict else None,
             "value": q.value or None, "tone": q.verdict or "none"} for q in qualities]
    return _radar(axes, [1 / 3, 2 / 3, 1.0], [{"level": 2 / 3, "cls": "is-usual", "label": "repère publié"}], 1.0)


def sleep_hrv(nights, today: date, usual: tuple | None) -> dict | None:
    """30 nights: asleep time (24 h, naps included) on x, the night's RMSSD on y; SDNN nights left out (another
    measure). `usual`: the VFC card's band, drawn as a horizontal stripe. None under 7 points."""
    pts = []
    for i in range(NIGHTS):
        d = today - timedelta(days=NIGHTS - 1 - i)
        n = nights.get(d)
        hrv = n.value("hrv") if n else None
        tst = nt.night_value(nights, d, "tst24") if n else None
        if hrv is None or tst is None or "(SDNN" in (n.source_of("hrv") or ""):
            continue
        pts.append((d, tst / 60, hrv))
    if len(pts) < 7:
        return None
    W, H, L, B = 320, 190, 34, 22
    x0, x1 = math.floor(min(p[1] for p in pts)) - 0.25, math.ceil(max(p[1] for p in pts)) + 0.25
    ys = [p[2] for p in pts] + (list(usual) if usual else [])
    span = max(max(ys) - min(ys), 10.0)
    y0, y1 = min(ys) - span * 0.1, max(ys) + span * 0.1
    X = lambda v: round(L + (v - x0) / (x1 - x0) * (W - L - 8), 1)  # noqa: E731
    Y = lambda v: round(H - B - (v - y0) / (y1 - y0) * (H - B - 10), 1)  # noqa: E731
    step = 5 if span < 30 else 10
    return {"W": W, "H": H, "L": L, "base": H - B,
            "dots": [{"x": X(t), "y": Y(v), "last": d == pts[-1][0],
                      "title": f"{viz.d_short(d)} · {viz.hm(round(t * 60))} · {round(v)} ms"} for d, t, v in pts],
            "band": {"y": Y(usual[1]), "h": round(Y(usual[0]) - Y(usual[1]), 1)} if usual else None,
            "xt": [{"x": X(h), "label": f"{h} h"} for h in range(math.ceil(x0), math.floor(x1) + 1)],
            "yt": [{"y": Y(v), "label": str(v)} for v in range(int(math.ceil(y0 / step) * step), int(y1) + 1, step)],
            "n": len(pts),
            "aria": f"Sommeil et VFC, {len(pts)} nuits : un point par nuit, la durée de sommeil en abscisse, "
                    f"la VFC en ordonnée."}


def _intense_minutes(s, max_hr: float) -> float:
    """Minutes at or above 80 % of the maximal HR: its laps or km splits when read (segs), else the whole session
    at its average HR; 0 without a heart rate."""
    limit = INTENSE * max_hr
    if s.segs:
        return sum(m for m, hr in s.segs if hr and hr >= limit)
    return s.minutes if s.hr and s.hr >= limit else 0.0


def weeks(sessions, until: date, max_hr: float | None) -> dict | None:
    """The 12 last Monday-weeks' moving time (the current one so far), each bar split into easy and intense
    minutes when a maximal HR is known; the 11 complete weeks' mean as a dashed line. None without any minute."""
    monday = until - timedelta(days=until.weekday())
    starts = [monday - timedelta(weeks=WEEKS - 1 - i) for i in range(WEEKS)]
    total, hard = [0.0] * WEEKS, [0.0] * WEEKS
    for s in sessions:
        i = (s.day - starts[0]).days // 7
        if 0 <= i < WEEKS and s.day <= until:
            total[i] += s.minutes
            if max_hr:
                hard[i] += min(s.minutes, _intense_minutes(s, max_hr))
    if not any(total):
        return None
    W, H, base = 320, 150, 128
    top = max(max(total), 60.0)
    k = (base - 12) / top
    slot = (W - 34) / WEEKS
    bw = round(slot * 0.68, 1)
    complete = [t for t in total[:-1]]
    mean = sum(complete) / len(complete) if complete else 0
    bars = []
    for i, (t, h) in enumerate(zip(total, hard)):
        x = round(i * slot + (slot - bw) / 2, 1)
        bars.append({"x": x, "w": bw, "y": round(base - t * k, 1), "h": round(t * k, 1),
                     "hy": round(base - h * k, 1), "hh": round(h * k, 1), "now": i == WEEKS - 1,
                     "title": f"Semaine du {viz.d_short(starts[i])} : {viz.hm(t)}"
                              + (f", dont {viz.hm(h)} intense" if max_hr and h else "")})
    easy_share = None
    if max_hr and sum(total):
        easy_share = round(100 * (1 - sum(hard) / sum(total)))
    return {"W": W, "H": H, "base": base, "bars": bars, "split": bool(max_hr),
            "mean": {"y": round(base - mean * k, 1), "label": viz.hm(round(mean / 5) * 5)} if mean else None,
            "xt": [{"x": round(i * slot + slot / 2, 1), "label": "cette sem." if i == WEEKS - 1 else f"S−{WEEKS - 1 - i}"}
                   for i in range(WEEKS) if i in (0, 4, 8, WEEKS - 1)],
            "easy": easy_share,
            "aria": f"Volume des {WEEKS} dernières semaines, de {viz.hm(min(total))} à {viz.hm(max(total))} par semaine."}


DONUT_R = 42  # the phases ring: its radius and stroke in its own 120-unit box
DONUT_W = 14


def donut(phases: dict | None) -> dict | None:
    """The night's phases as a ring (owner, 2026-12-18: « encore plus visuel »): each phase an arc as long as its
    minutes, in its calm colour (never a good/bad one), drawn clockwise from the top in the night's order of the
    legend (Éveil, Léger, Profond, Paradoxal: shares, not their sequence)."""
    parts = [p for p in (phases or {}).get("parts") or [] if p.get("min")]
    total = sum(p["min"] for p in parts)
    if not total:
        return None
    c = round(2 * math.pi * DONUT_R, 2)
    gap = 1.5 if len(parts) > 1 else 0.0
    arcs, at = [], 0.0
    for p in parts:
        length = c * p["min"] / total
        arcs.append({"key": p["key"], "name": p["name"], "hm": p["hm"], "pct": round(100 * p["min"] / total),
                     "dash": f"{max(length - gap, 0.5):.2f} {c:.2f}", "offset": f"{-at:.2f}"})
        at += length
    return {"r": DONUT_R, "w": DONUT_W, "c": c, "arcs": arcs}


def gauge(value: float | None, mean: float | None, band: tuple | None, digits: int = 0) -> dict | None:
    """A bullet gauge for one nightly signal: its usual band shaded, the 7-night mean a tick, last night a dot, on a
    track centred on the band and wide enough for both (3 band widths at least, H). None without a band or a
    value."""
    if value is None or not band:
        return None
    lo, hi = band
    centre, half = (lo + hi) / 2, max((hi - lo) / 2, 1e-6)
    reach = max(3 * half, *(abs(v - centre) * 1.25 for v in (value, mean) if v is not None))
    a, b = centre - reach, centre + reach
    X = lambda v: round(100 * (v - a) / (b - a), 1)  # noqa: E731  (% of the track)
    return {"band": {"x": X(lo), "w": round(X(hi) - X(lo), 1)}, "dot": X(value),
            "mean": X(mean) if mean is not None else None,
            "side": "in" if lo <= value <= hi else ("below" if value < lo else "above")}


CAL_WEEKS = 12
CAL_STEPS = (0, 30, 60, 90)  # (H) minutes per day: the four shades past « rest »


def calendar(sessions, until: date) -> dict | None:
    """12 weeks, one square per day (Monday on top), shaded by its moving minutes: a training calendar at a glance.
    None without a session in it."""
    monday = until - timedelta(days=until.weekday())
    first = monday - timedelta(weeks=CAL_WEEKS - 1)
    minutes: dict[date, float] = {}
    for s in sessions:
        if first <= s.day <= until:
            minutes[s.day] = minutes.get(s.day, 0.0) + s.minutes
    if not minutes:
        return None
    size, gap, left, top = 20, 4, 16, 14
    cells, months = [], []
    for w in range(CAL_WEEKS):
        start = first + timedelta(weeks=w)
        if w == 0 or start.month != (start - timedelta(weeks=1)).month:
            months.append({"x": left + w * (size + gap), "label": viz.MOIS[start.month - 1]})
        for d in range(7):
            day = start + timedelta(days=d)
            if day > until:
                continue
            m = minutes.get(day, 0.0)
            level = sum(m > t for t in CAL_STEPS)
            cells.append({"x": left + w * (size + gap), "y": top + d * (size + gap), "level": level,
                          "today": day == until,
                          "title": f"{viz.d_short(day)} : {viz.hm(m) if m else 'repos'}"})
    days = sum(1 for m in minutes.values() if m)
    return {"W": left + CAL_WEEKS * (size + gap), "H": top + 7 * (size + gap), "size": size, "cells": cells,
            "months": months, "rows": [{"y": top + d * (size + gap) + size - 6, "label": "LMMJVSD"[d]}
                                       for d in (0, 2, 4, 6)],
            "aria": f"Calendrier des {CAL_WEEKS} dernières semaines : {days} jours d’entraînement."}
