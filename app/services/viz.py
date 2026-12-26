"""Server-side geometry and French formatting for every interactive chart.

The server computes all geometry and every string, once; the Jinja macros in
partials/_viz.html draw the SVG; app/static/js/pf-viz.js only moves the
selection (no colour, no number formatting, no chart library in JS).

Each builder returns a plain dict with the geometry the macro needs and a
`data` JSON string for pf-viz.js:
    {x: [viewBox x per point], y: [[viewBox y | null per point] per series],
     d: [ISO date per point], r: [[date, value, context] readout strings],
     a: [full-sentence aria strings], h: [link | null], sel: default index,
     link: optional selector of a panel holding [data-night] children}
`d` is what links figures of one group (data-viz-group): selecting a day in
one selects the same date in the others, silently.

Formats (the house formats, one per kind, used everywhere):
- durations: « 5h50 », « 2h20 », « 45 min » (hm, rounded to the minute); spoken « 5 heures 50 »;
- climbs: « +2 401 m » (dplus);
- clock times: « 23:35 », rounded to 5 min for sleep times (approximate);
- numbers: decimal comma, true minus U+2212, narrow no-break space U+202F
  before units: « 58 ms », « −3 bpm »; a plain no-break space U+00A0 in the
  large readouts (a card's value, the habits, a ring): the display fonts have
  no U+202F, so it would glue the unit to the number (« 53ms »);
- dates: « mar. 6 oct. »; spoken « mardi 6 octobre ».
Layout: viewBox width 320 (the 358 px phone's content width), plot 0–288, the
y ticks right-aligned at 320; one slot per day/week, marks at slot centres so
stacked figures share an x axis.

Santé v4 (one page) adds: `ring` (the Récupération ring at the top),
`day_bars` (a card's bars, one per day: Récupération, Sommeil),
`night_card` (a nightly signal's dots, 7-night line and normal: VFC, FC de
nuit) and `timeline` (last night on a clock axis, or its hypnogram). The race
page and Activités keep `band_chart`, `bars`, `lines` and `dots`. No mark
without a label or a legend: the ring says its value and a word names it,
the cards' bars and lines have a legend or labelled lines.

An activity's page adds « Intervalles » (activity_laps.lap_chart, drawn by
viz_laps): one bar per lap across the session's time, its height its pace (a
bike's power, else its speed) above a floor taken from the session, the
efforts in the accent. Its bars differ in width, so its data adds `e` (each
bar's left edge: pf-viz.js selects the bar under the finger, not the nearest
centre) and `rows` (the laps' table, whose rows follow the selection).
"""
import json
import math
import statistics
from datetime import date, datetime, time, timedelta
from itertools import pairwise

from app.services.health_sources import phone_family

NNBSP = " "
NBSP = " "
MINUS = "−"
JOURS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
JOURS_L = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")
MOIS_L = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre")
W, X1 = 320, 288
GLYPH = {"race": "⚑", "long": "◆", "tag": "◇", "up": "▲", "down": "▼", "in": "●"}


def source_label(source):
    # Keep the full identity for curve breaks and baselines; never print device hashes.
    phone = phone_family(source)
    return f"{phone} · SDNN" if phone and "SDNN" in source else phone or source


# ── formats ─────────────────────────────────────────────────────────────────

def num(v: float, digits: int = 0, unit: str = "") -> str:
    """58.4 → « 58 », (1.25, 1) → « 1,3 », (−3, unit bpm) → « −3 bpm »."""
    s = f"{v:.{digits}f}".replace(".", ",").replace("-", MINUS)
    if s in (f"{MINUS}0", f"{MINUS}0,0"):
        s = s[1:]
    return f"{s}{NNBSP}{unit}" if unit else s


def fr_num(v, digits: int | None = None) -> str:
    """Jinja filter: the number as the page printed it (str(v), or %.{digits}f), its decimal point a comma."""
    return (str(v) if digits is None else f"{v:.{digits}f}").replace(".", ",")


def fr_int(v) -> str:
    """Jinja filter: a whole number grouped by thousands as dplus groups it: 2100 → « 2 100 » (narrow no-break
    space), so an activity's row and its week's heading print a climb alike."""
    return f"{int(round(v or 0)):,}".replace(",", NNBSP)


def span(lo: float, hi: float, digits: int = 0) -> str:
    """A usual range as printed: « 46–50 », or « ≈ 48 » when its ends round to one value (a band narrower than
    the last digit: « 48–48 » said nothing of a range)."""
    a, b = num(lo, digits), num(hi, digits)
    return f"≈{NBSP}{a}" if a == b else f"{a}–{b}"


def span_long(lo: float, hi: float, digits: int = 0, between: bool = True) -> str:
    """span, spoken: « entre 46 et 50 » (`between`, else « 46 à 50 »), « autour de 48 »."""
    a, b = num(lo, digits), num(hi, digits)
    return f"autour de {a}" if a == b else f"entre {a} et {b}" if between else f"{a} à {b}"


def signed(v: float, digits: int = 0, unit: str = "") -> str:
    """« +3 bpm », « −3 bpm », « 0 bpm »."""
    out = num(v, digits, unit)
    return ("+" + out) if round(v, digits) > 0 else out


def hm(minutes: float) -> str:
    """The house duration: 350 → « 5h50 », 45 → « 45 min »."""
    m = int(round(minutes))
    return f"{m // 60}h{m % 60:02d}" if m >= 60 else f"{m} min"


def dplus(metres: float) -> str:
    """A week's or a run's climb: « +2 401 m » (rounded; the list's week headings and A1 print it alike)."""
    return "+" + f"{int(round(metres)):,}".replace(",", NNBSP) + f"{NNBSP}m"


def _spoken(minutes: float) -> str:
    """A step's duration spoken: 8 → « 8 minutes », 0.5 → « 30 secondes », 1.5 → « 1 minute 30 »."""
    s = int(round(minutes * 60))
    if s < 60:
        return f"{s} secondes"
    m = s // 60
    return f"{m} minute{'s' if m > 1 else ''}" + (f" {s % 60:02d}" if s % 60 else "")


def hm_long(minutes: float) -> str:
    """Spoken: 350 → « 5 heures 50 », 65 → « 1 heure 05 », 480 → « 8 heures », 45 → « 45 minutes »."""
    m = int(round(minutes))
    if m < 60:
        return f"{m} minute{'s' if m > 1 else ''}"
    h = m // 60
    return f"{h} heure{'s' if h > 1 else ''}" + (f" {m % 60:02d}" if m % 60 else "")


def round5(t: datetime) -> datetime:
    m = round((t.hour * 60 + t.minute + t.second / 60) / 5) * 5
    return datetime.combine(t.date(), time(0)) + timedelta(minutes=m)


def clock(t: datetime, five: bool = True) -> str:
    """« 23:35 » (to the nearest 5 min by default: the watch's times are approximate)."""
    t = round5(t) if five else t
    return f"{t.hour:02d}:{t.minute:02d}"


def d_short(d: date) -> str:
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"


def d_long(d: date) -> str:
    return f"{JOURS_L[d.weekday()]} {d.day} {MOIS_L[d.month - 1]}"


def d_full(d: date) -> str:
    """A past day as every page writes it: « 19 nov. 2026 » (never « 19/11/2026 »)."""
    return f"{d.day} {MOIS[d.month - 1]} {d.year}"


def d_day(d: date) -> str:
    """Axis label: « mar. 6 »."""
    return f"{JOURS[d.weekday()]} {d.day}"


def night_label(d: date) -> str:
    """« nuit du lun. 5 au mar. 6 » for the night ending on `d`."""
    return f"nuit du {d_day(d - timedelta(days=1))} au {d_day(d)}"


def selection_date(d: date, *, night: bool = False) -> str:
    """Compact dates shared by Santé cards; a night is dated by its wake."""
    if not night:
        return f"{d.day} {MOIS[d.month - 1]}"
    before = d - timedelta(days=1)
    start = str(before.day) + (f" {MOIS[before.month - 1]}" if before.month != d.month else "")
    return f"{start} → {d.day} {MOIS[d.month - 1]}"


def card_average(c: dict, values: list, *, unit: str = "", digits: int = 0) -> dict:
    """Measured points only; leave selected values intact and keep the mean visible."""
    kept = [v for v in values if v is not None]
    if not kept:
        return c
    value = num(sum(kept) / len(kept), digits, unit).replace(NNBSP, NBSP)
    c["average"] = value
    return rest(c, [value, "en moyenne", "", c["read"][3] if len(c["read"]) > 3 else ""], f"{c['summary']}. Moyenne : {value}.")


def card_level(c: dict, level: float, label: str, *, unit: str = "", digits: int = 0) -> dict:
    """The card rests on where the measure is now: its trailing mean on the latest measure (« 74,5 kg · moyenne 14 jours »),
    never the mean of everything drawn (weigh-ins of October under this week's read 73,1 kg at 74,5: owner's
    capture, 2026-12-26)."""
    value = num(level, digits, unit).replace(NNBSP, NBSP)
    c["average"], c["average_label"], c["level"] = value, label, level
    return rest(c, [value, label, "", c["read"][3] if len(c["read"]) > 3 else ""],
                f"{c['summary']}. {label[0].upper()}{label[1:]} : {value}.")


def sleep_readout(main: float | None, nap: float | None) -> str:
    """« Nuit 5h50 · sieste 2h20 · 8h10 sur 24 h »; without a nap « Nuit 7h20 sur 24 h »;
    without a main episode « Sieste 1h22 · pas de nuit mesurée »."""
    if main is None:
        return f"Sieste {hm(nap)} · pas de nuit mesurée" if nap else "—"
    if nap:
        return f"Nuit {hm(main)} · sieste {hm(nap)} · {hm(main + nap)} sur 24{NNBSP}h"
    return f"Nuit {hm(main)} sur 24{NNBSP}h"


def sleep_spoken(main: float | None, nap: float | None) -> str:
    if main is None:
        return f"sieste {hm_long(nap)}, pas de nuit mesurée" if nap else "pas de mesure"
    if nap:
        return f"nuit {hm_long(main)}, sieste {hm_long(nap)}, {hm_long(main + nap)} sur 24 heures"
    return f"{hm_long(main)} de sommeil sur 24 heures"


# ── helpers ─────────────────────────────────────────────────────────────────

def slot_x(n: int) -> list[float]:
    """The centre of each of n slots across the plot."""
    slot = X1 / max(n, 1)
    return [round(slot * (i + 0.5), 1) for i in range(n)]


def nice_ticks(lo: float, hi: float, n: int = 3) -> list[float]:
    """A bounded set of round values inside [lo, hi], at any magnitude."""
    span = hi - lo
    step = next((s for s in (1, 2, 5, 10, 20, 25, 30, 50, 60, 100, 120, 200, 500)
                 if span / s <= n + 1), None)
    if step is None:
        target = span / (n + 1)
        magnitude = 10 ** math.floor(math.log10(target))
        step = next(s * magnitude for s in (1, 2, 5, 10) if s * magnitude >= target)
    a = math.ceil(lo / step) * step
    return [a + i * step for i in range(int((hi - a) / step) + 1) if a + i * step <= hi]


def round_span(values, min_span: float) -> tuple[float, float, float]:
    """The round values around the points, never narrower than `min_span`, and their step: the first and the last line
    of the axis carry their number too, and no point lies past the last number."""
    vals = [v for v in values if v is not None] or [0.0]
    lo, hi = min(vals), max(vals)
    ticks = nice_ticks(0, max(hi - lo, min_span), 2)
    step = ticks[1] - ticks[0]
    a, b = math.floor(lo / step), math.ceil(hi / step)
    while (b - a) * step < min_span:  # one more step on the side where the points are closest to the edge
        if hi - b * step > a * step - lo:
            b += 1
        else:
            a -= 1
    return a * step, b * step, step


def span_of(values, min_span: float, pad: float = 0.08) -> tuple[float, float]:
    """[lo, hi] covering the values, never narrower than `min_span` (noise must
    not look like a trend: HRV ≥ 20 ms, nightly HR ≥ 8 bpm, easy-pace HR ≥ 10)."""
    vals = [v for v in values if v is not None]
    if not vals:
        return 0.0, float(min_span)
    lo, hi = min(vals), max(vals)
    if hi - lo < min_span:
        mid = (hi + lo) / 2
        lo, hi = mid - min_span / 2, mid + min_span / 2
    p = (hi - lo) * pad
    return lo - p, hi + p


def scale(lo: float, hi: float, y0: float, y1: float):
    """value → viewBox y (y0 at the top for hi, y1 at the bottom for lo)."""
    return lambda v: None if v is None else round(y1 - (v - lo) / ((hi - lo) or 1) * (y1 - y0), 1)


def rolling(values: list, i: int, k: int = 7, need: int = 3, log: bool = False) -> float | None:
    """Mean of the last k points ending at i (geometric when `log`), None under `need` values."""
    w = [v for v in values[max(0, i - k + 1): i + 1] if v is not None]
    if len(w) < need:
        return None
    return math.exp(statistics.fmean(math.log(v) for v in w)) if log else statistics.fmean(w)


def paths(xs, ys, lone: bool = True, half: float = 0, groups=None) -> str:
    """Polyline broken wherever a value is missing (never drawn across a gap).
    `lone=False` leaves out a point with no neighbour: a move alone draws
    nothing, so the path is empty when no segment is drawn (and its legend
    item can go with it). `half` > 0: a point with no neighbour becomes a
    level stroke across its slot (a band's edge on its one night)."""
    runs, run = [], []
    for i, (x, y) in enumerate(zip(xs, ys)):
        if groups is not None and i and groups[i] != groups[i - 1]:
            if run:
                runs.append(run)
            run = []
        if y is None:
            if run:
                runs.append(run)
            run = []
            continue
        run.append((x, y))
    if run:
        runs.append(run)
    out = []
    for r in runs:
        if len(r) == 1 and half:
            (x, y), = r
            out.append(f"M{x - half:.1f} {y:.1f} L{x + half:.1f} {y:.1f}")
        elif lone or len(r) > 1:
            out.append(" ".join(f"{'L' if k else 'M'}{x:.1f} {y:.1f}" for k, (x, y) in enumerate(r)))
    return " ".join(out)


def band_polys(xs, lo, hi, half: float = 0, groups=None) -> list[str]:
    """The band as polygons, one per unbroken run (y already scaled). `half` > 0:
    a run of one day spans its slot (x ± half), so a band known on a single
    night (the first « provisoire » one, after a gap) still shows."""
    polys, run = [], []
    rows = []
    for i, row in enumerate(zip(xs, lo, hi)):
        if groups is not None and i and groups[i] != groups[i - 1]:
            rows.append((None, None, None))
        rows.append(row)
    for x, a, b in rows + [(None, None, None)]:
        if a is None or b is None:
            if len(run) > 1:
                top = " ".join(f"{x:.1f},{b:.1f}" for x, _, b in run)
                bot = " ".join(f"{x:.1f},{a:.1f}" for x, a, _ in reversed(run))
                polys.append(f"{top} {bot}")
            elif run and half:
                (x0, a0, b0), = run
                polys.append(f"{x0 - half:.1f},{b0:.1f} {x0 + half:.1f},{b0:.1f} {x0 + half:.1f},{a0:.1f} {x0 - half:.1f},{a0:.1f}")
            run = []
        else:
            run.append((x, a, b))
    return polys


def _data(xs, ys, days, r, a, h=None, sel=None, link=None, t=None, night=False) -> dict:
    """{data: the JSON pf-viz.js reads, read: the default readout (printed by
    the server: the chart is complete without JS), sel, n}. `t`: a tone per
    point (ok, warn, danger or ""), set on the figure as data-tone with the
    selection (the readout's word wears it: CSS, never JS colour)."""
    sel = (len(xs) - 1 if sel is None else sel) if xs else None
    h = h or [None] * len(xs)
    dates = [d_short(d) for d in days]
    selection_dates = [selection_date(d, night=night) for d in days]
    out = {"x": xs, "y": ys, "d": [d.isoformat() for d in days], "dateLabels": dates, "selectionDates": selection_dates,
           "r": r, "a": a, "h": h, "sel": sel}
    if link:
        out["link"] = link
    if t:
        out["t"] = t
    data = json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    # `links`: a slot has a link, so the figure reserves its row; `link_now`: the default slot's (printed by the server)
    return {"data": data, "read": r[sel] if xs else ["", "—", ""], "aria_now": a[sel] if xs else "", "sel": sel,
            "date_now": dates[sel] if xs else "", "selection_date_now": selection_dates[sel] if xs else "",
            "n": len(xs), "links": any(h), "link_now": h[sel] if xs else None,
            "tone_now": (t[sel] if t and xs and sel is not None and sel < len(t) else "") or ""}


def rest(c: dict, read: list[str], aria: str, back: int | None = None) -> dict:
    """Give a built figure a resting readout, shown until a touch (pf-viz.js
    D.rest: one step after the last point; Esc and End come back to it), with
    nothing selected. For a figure whose latest value another page or block
    already prints (Activités' week headings, Santé › Sommeil's last night):
    each number is printed once. `back`: where ‹ (or ←) from the rest lands
    when the last slots are still to come (default: the last point)."""
    data = json.loads(c["data"].replace("<\\/", "</"))
    data["rest"], data["restA"], data["sel"] = read, aria, len(data["x"])
    if back is not None:
        data["back"] = back
    c["data"] = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    c.update(read=read, date_now="", selection_date_now="", aria_now=aria, sel=len(data["x"]), rest=True, link_now=None, tone_now="")
    return c


def x_labels(days: list[date], xs: list[float]) -> list[dict]:
    """Mondays as « lun. 5 » up to a month, the 1st of each month as « oct. » beyond; weekly slots:
    the first week of every other month."""
    n = len(days)
    if n > 1 and (days[1] - days[0]).days == 7:  # weekly slots: the first week of every other month
        out, prev = [], None
        for d, x in zip(days, xs):
            if d.month != prev and d.month % 2 == 1:
                out.append({"x": x, "label": MOIS[d.month - 1]})
            prev = d.month
        return out
    if n <= 31:
        return [{"x": x, "label": d_day(d)} for d, x in zip(days, xs) if d.weekday() == 0]
    return [{"x": x, "label": MOIS[d.month - 1]} for d, x in zip(days, xs) if d.day == 1 and (n <= 120 or
                                                                                             d.month % 2 == 1)]


def events(days: list[date], xs: list[float], races=(), longs=()) -> dict:
    """⚑ races (a labelled flag + hairline) and ◆ long outings (under the axis)."""
    idx = {d: i for i, d in enumerate(days)}
    return {"races": [{"x": xs[idx[d]], "name": nm} for d, nm in races if d in idx],
            "longs": [{"x": xs[idx[d]]} for d in longs if d in idx]}


def flag_days(c: dict | None, marks) -> None:
    """A dashed hairline on each marked day a chart draws, `marks` [(day, name)] (Santé's stacked curves: a race,
    its name printed once over them)."""
    if not c or not marks or "data" not in c:
        return
    data = json.loads(c["data"])
    at = dict(zip(data["d"], data["x"]))
    c["flags"] = [{"x": at[d.isoformat()], "name": name} for d, name in marks if d.isoformat() in at]


def _context(d: date, races=(), longs=(), tags: dict | None = None) -> list[str]:
    out = [f"{GLYPH['race']} {nm}" for dd, nm in races if dd == d]
    out += [f"{GLYPH['long']} sortie longue" for dd in longs if dd == d]
    out += [f"{GLYPH['tag']} {w}" for w in (tags or {}).get(d, [])]
    return out


# ── K2 band chart: one to three stacked panels on one x axis ────────────────

PANEL_H, PANEL_GAP, FLAG = 92, 18, 22


def band_chart(key: str, days: list[date], panels: list[dict], *, races=(), longs=(), tags=None, sel=None,
               title: str = "", slot_labels: list[tuple[str, str]] | None = None, unit_word: str = "nuits",
               labels: bool = True) -> dict:
    """Stacked panels sharing one x axis, one scrub and one readout (« Cœur la
    nuit »: VFC above, FC de nuit below, respiration as a slim third panel).
    Each panel: {name, unit, unit_long, values: [per day], band: [(lo, hi) |
    None per day], mean: [7-night mean | None per day] (drawn, never printed),
    min_span, digits, up_is: "warn" | "muted" (what « au-dessus » means), h,
    judge: [bool per day] (optional: a night drawn but never judged, e.g. in
    J-7 → J+7 around a race, gets no out-of-band word nor hollow dot), prov:
    [bool per day] (optional: a « provisoire » band, 7 to 13 nights, H: its
    normal and its words say « (provisoire) »)}.
    Readout: [date, « VFC 58 ms · FC 46 bpm », « normale 55–63 · ◇ en altitude »];
    an out-of-band night is a hollow dot and the word « au-dessus » /
    « en dessous », never colour alone. A night with a context tag (`tags`)
    is drawn as a small diamond (◇). `slot_labels`: [(readout, spoken)] per
    slot when the slots are not nights (the weekly « 1 an » view).
    `labels=False` draws the band without judging any night, as if every
    panel's `judge` were False (the race window: no flag, evidence rows 24–25)."""
    n = len(days)
    xs = slot_x(n)
    out_panels, y_series = [], []
    top = FLAG
    for p in panels:
        h = p.get("h", PANEL_H)
        lo_b = [b[0] if b else None for b in p["band"]]
        hi_b = [b[1] if b else None for b in p["band"]]
        lo, hi = span_of(p["values"] + lo_b + hi_b + p.get("mean", []), p.get("min_span", 0))
        y = scale(lo, hi, top, top + h)
        yv = [y(v) for v in p["values"]]
        dots = []
        judge = [False] * n if not labels else (p.get("judge") or [True] * n)
        for i, v in enumerate(p["values"]):
            if v is None:
                continue
            b = p["band"][i] if judge[i] else None
            out = "up" if b and v > b[1] else "down" if b and v < b[0] else None
            dots.append({"x": xs[i], "y": yv[i], "out": out, "i": i, "tag": bool((tags or {}).get(days[i]))})
        out_panels.append({
            "name": p["name"], "top": top, "bottom": top + h,
            "band": band_polys(xs, [y(v) for v in lo_b], [y(v) for v in hi_b], half=X1 / max(n, 1) / 2),
            "edge_lo": paths(xs, [y(v) for v in lo_b], half=X1 / max(n, 1) / 2),
            "edge_hi": paths(xs, [y(v) for v in hi_b], half=X1 / max(n, 1) / 2),
            "mean": paths(xs, [y(v) for v in p.get("mean", [None] * n)]), "dots": dots,
            "ticks": [{"y": y(t), "label": num(t)} for t in nice_ticks(lo, hi, 2)],
            "label_y": top + 11,
        })
        y_series.append(yv)
        top += h + PANEL_GAP
    H = top - PANEL_GAP + 20
    r, a = [], []
    for i, d in enumerate(days):
        vals, normals, spoken = [], [], []
        label, said = slot_labels[i] if slot_labels else (night_label(d), d_long(d))
        for p in panels:
            v, b, dg = p["values"][i], p["band"][i], p.get("digits", 0)
            if v is None:
                continue
            word = ""
            judged = labels and (p.get("judge") or [True] * n)[i]
            prov = bool(b and (p.get("prov") or [False] * n)[i])
            if judged and b and v > b[1]:
                word = " au-dessus" + (" (provisoire)" if prov else "")
            elif judged and b and v < b[0]:
                word = " en dessous" + (" (provisoire)" if prov else "")
            vals.append(f"{p['name']} {num(v, dg, p['unit'])}{word}")
            if b:
                normals.append((f"{p['name']} {span(b[0], b[1], dg)}" if len(panels) > 1
                                else span(b[0], b[1], dg), prov))
            spoken.append(f"{p['name']} {num(v, dg)} {p['unit_long']}{word}"
                          + (f", ta normale{' provisoire' if prov else ''} {span_long(b[0], b[1], dg, False)}"
                             if b else ""))
        ctx = _context(d, races, longs, tags)
        if not vals:
            r.append([label, "—", " · ".join(["pas de montre cette nuit" if not slot_labels else "pas assez de nuits"]
                                             + ctx)])
            a.append(". ".join([f"{said} : pas de mesure"] + ctx))
            continue
        # « normale 55–63 », « normale provisoire VFC 55–63, FC 44–50 » (7 to 13 nights, H), a mix said per panel
        if not normals:
            normal = ""
        elif all(pv for _, pv in normals) or not any(pv for _, pv in normals):
            normal = ("normale provisoire " if normals[0][1] else "normale ") + ", ".join(t for t, _ in normals)
        else:
            normal = "normale " + ", ".join(t + (" (provisoire)" if pv else "") for t, pv in normals)
        r.append([label, " · ".join(vals), " · ".join(([normal] if normal else []) + ctx)])
        a.append(f"{said} : " + ", ".join(spoken) + "".join(f". {c}" for c in ctx))
    ev = events(days, xs, races, longs)
    measured = sum(1 for i in range(n) if any(p["values"][i] is not None for p in panels))
    return {"key": key, "n": n, "W": W, "H": H, "X1": X1, "panels": out_panels, "xt": x_labels(days, xs), **ev,
            "dot_r": 2.5 if n <= 31 else 1.6 if n <= 120 else 1.0, "flag_y": FLAG - 3,
            "summary": f"{title}, {n} {unit_word} : {measured} mesuré{'e' if unit_word == 'nuits' else ''}"
                       f"{'s' if measured > 1 else ''}",
            **_data(xs, y_series, days, r, a, sel=sel)}


# ── K7 bars: weeks, taper (planned vs done), 24-h nights on the race page ───

BARS = (14, 132)


def bars(days: list[date], values: list, *, readouts: list[list[str]], arias: list[str], links=None,
         secondary: list | None = None, planned: list | None = None, target: tuple | None = None,
         reference: float | None = None, races=(), longs=(), min_top: float = 0, sel=None,
         label_fmt=None) -> dict:
    """Vertical bars, one per slot (a week, a day): `values` (None = empty
    slot), an optional thin second mark (`secondary`, e.g. D+, on its own
    scale under the bars), `planned` bars drawn as outlines behind, a `target`
    band (lo, hi) in the values' unit (the taper's −41–60 %), a `reference`
    line. Links go through the readout (`links`), never inside the SVG."""
    n = len(days)
    xs = slot_x(n)
    slot = X1 / max(n, 1)
    bw = round(min(18, slot * 0.62), 1)
    vals = [v for v in values + (planned or []) if v is not None] + [min_top] + list(target or ())
    if reference is not None:
        vals.append(reference)
    y = scale(0, max(vals) * 1.08 or 1, BARS[0], BARS[1])
    out = []
    for i, v in enumerate(values):
        b = {"i": i, "x": round(xs[i] - bw / 2, 1), "w": bw}
        if v is not None:
            b.update(y=y(v), h=round(BARS[1] - y(v), 1))
        if planned and planned[i] is not None:
            b["plan"] = {"y": y(planned[i]), "h": round(BARS[1] - y(planned[i]), 1)}
        out.append(b)
    sec = None
    if secondary:
        smax = max([v for v in secondary if v is not None] or [1])
        sec = [{"x": round(xs[i] - bw / 2, 1), "w": bw, "h": round(8 * v / smax, 1)} for i, v in enumerate(secondary)
               if v]
    ev = events(days, xs, races, longs)
    labels = [{"x": xs[i], "label": (label_fmt or d_day)(d)} for i, d in enumerate(days) if (n - 1 - i) % 2 == 0]
    return {"n": n, "W": W, "H": 168, "X1": X1, "bars": out, "secondary": sec, "base": BARS[1],
            "target": {"y": y(target[1]), "h": round(y(target[0]) - y(target[1]), 1)} if target else None,
            "reference": y(reference) if reference is not None else None, "xt": labels, **ev,
            **_data(xs, [], days, readouts, arias, h=links, sel=sel)}


# ── K2 variant: two directly labelled lines (fond et fatigue) ───────────────

def ticks_at(xt: list[dict], xs: list[float]) -> list[list]:
    """The x labels as [slot index, label], for ECharts (static/js/sante-charts.js draws Santé's charts)."""
    at = {round(x, 1): i for i, x in enumerate(xs)}
    return [[at[round(t["x"], 1)], t["label"]] for t in xt if round(t["x"], 1) in at]


def _r(v, digits: int = 2):
    return None if v is None else round(v, digits)


def lines(days: list[date], series: list[dict], *, races=(), sel=None, title: str = "") -> dict:
    """Two (or more) lines on one scale, each labelled at its right end, no y
    numbers; the readout is the date only (no ratio, no %). Each series:
    {name, values, cls}."""
    n = len(days)
    xs = slot_x(n)
    lo, hi = span_of([v for s in series for v in s["values"]], 1)
    lo = min(lo, 0)
    y = scale(lo, hi, 16, 120)
    out = []
    for s in series:
        ys = [y(v) for v in s["values"]]
        last = max((i for i, v in enumerate(ys) if v is not None), default=None)
        out.append({"name": s["name"], "cls": s.get("cls", ""), "path": paths(xs, ys),
                    "end": {"x": xs[last], "y": ys[last]} if last is not None else None})
    r = [[d_short(d), "", ""] for d in days]
    a = [f"{d_long(d)}" for d in days]
    ev = events(days, xs, races)
    ec = {"kind": "lines", "ticks": ticks_at(x_labels(days, xs), xs), "lohi": [lo, hi],
          "series": [{"name": s["name"], "cls": s.get("cls", ""), "v": [_r(v) for v in s["values"]]} for s in series]}
    return {"n": n, "W": W, "H": 140, "X1": X1, "series": out, "xt": x_labels(days, xs), **ev, "ec": ec,
            "summary": title, **_data(xs, [[y(v) for v in s["values"]] for s in series], days, r, a, sel=sel)}


# ── K8 dots: one per run (FC en footing) ────────────────────────────────────

def dots(days: list[date], points: list[dict], *, band: list | None = None, min_span: float = 10, sel=None,
         unit: str = "bpm", unit_long: str = "battements par minute", line: list | None = None) -> dict:
    """One dot per run on a day axis: {day, value, hot (hollow, with the word),
    href, label}; `band`: [(lo, hi) | None per day] (rolling median ± 3 bpm, H);
    `line`: a value or None per day, drawn as the chart's main mark over small faint dots (the trend the eye
    reads first; the dots stay to touch). The readout steps run by run."""
    pts = sorted(points, key=lambda p: p["day"])
    idx = {d: i for i, d in enumerate(days)}
    xs_all = slot_x(len(days))
    lo_b = [b[0] if b else None for b in (band or [None] * len(days))]
    hi_b = [b[1] if b else None for b in (band or [None] * len(days))]
    lo, hi = span_of([p["value"] for p in pts] + lo_b + hi_b + [v for v in (line or []) if v is not None], min_span)
    y = scale(lo, hi, 16, 120)
    out, xs, ys, ds, r, a, h = [], [], [], [], [], [], []
    for k, p in enumerate(pts):
        if p["day"] not in idx:
            continue
        x = xs_all[idx[p["day"]]]
        out.append({"i": len(xs), "x": x, "y": y(p["value"]), "hot": bool(p.get("hot"))})
        xs.append(x)
        ys.append(y(p["value"]))
        ds.append(p["day"])
        word = " · journée chaude" if p.get("hot") else ""
        r.append([d_short(p["day"]), num(p["value"], 0, unit), (p.get("label") or "") + word])
        a.append(f"{d_long(p['day'])} : {num(p['value'])} {unit_long}" + (", journée chaude" if p.get("hot") else ""))
        h.append(p.get("href"))
    ec = {"kind": "dots", "n": len(days), "ticks": ticks_at(x_labels(days, xs_all), xs_all), "lohi": [lo, hi],
          "pts": [[idx[d], _r(v), bool(p.get("hot"))] for d, v, p in
                  ((p["day"], p["value"], p) for p in pts) if d in idx],
          "lo": [_r(v) for v in lo_b], "hi": [_r(v) for v in hi_b],
          "line": [_r(v) for v in line] if line else None}
    return {"n": len(xs), "W": W, "H": 140, "X1": X1, "dots": out, "ec": ec,
            "band": band_polys(xs_all, [y(v) for v in lo_b], [y(v) for v in hi_b]),
            "trend_line": paths(xs_all, [y(v) if v is not None else None for v in line], lone=False) if line else "",
            "ticks": [{"y": y(t), "label": num(t)} for t in nice_ticks(lo, hi, 3)],
            "xt": x_labels(days, xs_all), **_data(xs, [ys], ds, r, a, h=h, sel=sel)}


# ── V1 ring: Santé's Récupération ring (v4.4: the only one) ─────────────────

RING_R, RING_W = 42, 11  # viewBox 100 × 100: the radius and a bold stroke
RING_C = round(2 * math.pi * RING_R, 2)


def ring(key: str, fill: float | None, value: str, label: str | None, sub: str | None = None, *,
         tone: str = "accent", href: str | None = None, aria: str = "", note: str | None = None,
         unit: str | None = None, over: float | None = None) -> dict:
    """One ring: the track, an arc up to `fill` (0–1, from the top, clockwise;
    None or 0: the track alone), the value in the middle (formatted by the
    caller, printed once), the label under it (None when a word next to the
    ring names it: Santé's state) and a short word (`sub`), and `note`, a
    word that says what the arc compares (« plus que d'habitude »): no mark
    without words. `tone` (ok, warn, danger, accent) is the CSS's colour; the
    value and the words say it too, never colour alone. `href`: what it sums
    up (None: a plain ring, never a link to nothing). `unit`: printed smaller
    after the value, on its baseline (« 65 % »). `over` (0–1): what goes beyond the full ring, drawn as a second lap
    over the first in the text's colour (Entraînement above its usual week: the value says it too)."""
    f = 0.0 if fill is None else max(0.0, min(1.0, fill))
    dash = round(f * RING_C, 2)
    lap = round(max(0.0, min(1.0, over or 0.0)) * RING_C, 2)
    return {"key": key, "value": value, "label": label, "sub": sub, "tone": tone, "href": href, "aria": aria,
            "r": RING_R, "w": RING_W, "c": RING_C, "dash": dash, "over": lap, "note": note, "unit": unit}


# ── V2 card bars: one bar per day (Récupération, Sommeil, Charge) ───────────

def day_bars(key: str, days: list[date], values: list, *, readouts: list[list[str]], arias: list[str],
             stack: list | None = None, classes: list | None = None, links: list | None = None,
             y_max: float | None = None, reference: tuple[float, str] | None = None, lines=(),
             clip: float | None = None, tones: list | None = None, trend: list | None = None,
             today: int | None = None, sel=None, H: int = 128, summary: str = "", min_top: float = 0,
             hatched: list | None = None, targets: list | None = None, trend_sources: list | None = None, phase_parts: list | None = None) -> dict:
    """Vertical bars, one per day (Santé's cards): `values` (None: an empty
    slot, `miss`, where nothing is drawn — no mark for a missing measure,
    owner 2026-10-08: « s'il n'y a pas de mesure tu ne mets rien, pas de
    point »; its readout says so), an optional lighter part on top
    (`stack`: the naps over the night), a class per bar (`classes`: the
    state's tone), a fixed top (`y_max`: 100 for a score) or the data's, a
    `reference` line (value, label: « 7 h », Johnston 2020), faint `lines`
    [(value, label)] labelled on the right (the score's 40 and 70: the bands,
    never colour alone), `clip`: the top of the axis when one day dwarfs the
    others (that bar runs to the top with a break mark, its value in the
    readout), `tones` (a tone per day for the readout's word), `trend` (a
    value per day drawn as a line over faint bars: a long range's 7-night
    mean), today's day number on a disc (`today`), `hatched` (a bar drawn
    hatched and outlined in its colour: a score estimated without a night
    measured; the card's legend says so). Under the bars: the day of
    the month for 16 slots or fewer, Mondays or months beyond (x_labels). The
    readouts are the caller's ([value, word, the day · context], Santé's
    compact two lines); links go through the readout."""
    n = len(days)
    xs = slot_x(n)
    slot = X1 / max(n, 1)
    bw = round(max(1.4, min(14.0, slot * 0.64)), 1)
    tops = [(v or 0) + ((stack[i] or 0) if stack else 0) for i, v in enumerate(values)]
    if clip is not None:
        top = clip
    elif y_max is not None:
        top = y_max
    else:
        top = max(tops + [v for v in (targets or []) + (trend or []) if v is not None]
                  + [min_top, reference[0] if reference else 0, 1]) * 1.12
    base, y0 = H - 22, 8
    y = scale(0, top, y0, base)
    out = []
    for i, v in enumerate(values):
        b: dict = {"i": i, "x": round(xs[i] - bw / 2, 1), "w": bw, "cx": xs[i], "cls": (classes[i] if classes else "") or "",
             "today": i == today, "est": bool(hatched and hatched[i] and v is not None)}
        nap = stack[i] if stack else None
        if v is None and not nap:
            b["miss"] = True
        elif clip is not None and tops[i] > clip:
            b.update(y=y0, h=round(base - y0, 1), brk=y0 + 9)  # past the axis: to the top, broken
        else:
            yv = y(v or 0)
            b.update(y=yv, h=round(base - yv, 1))
            if nap:
                yt = y((v or 0) + nap)
                b["top"] = {"y": yt, "h": round(yv - yt, 1)}
        if phase_parts and phase_parts[i] and v is not None and v > 0:
            # The recorded night total remains authoritative; the watch's phase
            # proportions subdivide it without changing the duration or naps.
            parts = phase_parts[i]
            total = sum(part["value"] for part in parts)
            if total:
                acc = 0.0
                b["phases"] = []
                for part in parts:
                    start = acc
                    acc += v * part["value"] / total
                    b["phases"].append({"key": part["key"], "y": y(acc), "h": round(y(start) - y(acc), 2), "label": part["label"]})
        out.append(b)
    if n <= 16:
        xt = [{"x": xs[i], "label": str(d.day), "today": i == today} for i, d in enumerate(days)]
    else:
        xt = x_labels(days, xs)
    ec = {"kind": "bars", "ticks": [[i, t["label"]] for i, t in enumerate(xt)] if n <= 16 else ticks_at(xt, xs),
          "top": _r(top), "v": [_r(v) for v in values], "stack": [_r(v) for v in stack] if stack else None,
          "phases": [[[q["key"], _r(v * q["value"] / sum(x["value"] for x in pp))] for q in pp]
                     if pp and v and sum(x["value"] for x in pp) else None
                     for v, pp in zip(values, phase_parts)] if phase_parts else None,
          "cls": [(classes[i] if classes else "") or "" for i in range(n)],
          "est": [bool(hatched and hatched[i] and values[i] is not None) for i in range(n)],
          "ref": [reference[0], reference[1]] if reference else None,
          "lines": [[v, lab] for v, lab in lines], "clip": clip,
          "trend": [_r(v) for v in trend] if trend else None, "groups": trend_sources,
          "targets": [_r(v) if values[i] is not None else None for i, v in enumerate(targets)] if targets else None,
          "today": today}
    return {"key": key, "n": n, "W": W, "H": H, "X1": X1, "base": base, "top": y0, "bars": out, "xt": xt, "ec": ec,
            "hatched": sorted({b["cls"] for b in out if b["est"]}),
            "slot": round(slot, 2), "ref": {"y": y(reference[0]), "label": reference[1]} if reference else None,
            "lines": [{"y": y(v), "label": lab} for v, lab in lines], "rx": round(min(3.0, bw / 2), 1),
            # A valid rolling value survives a missing raw day; missing windows
            # and source changes still break the curve. Never synthesize a bar.
            "trend": paths(xs, [y(min(v, top)) if v is not None else None for v in trend],
                           half=min(slot / 4, 3), groups=trend_sources) if trend else None,
            "targets": paths(xs, [y(v) if values[i] is not None else None
                                   for i, v in enumerate(targets)]) if targets else None,
            "summary": summary, **_data(xs, [], days, readouts, arias, h=links, sel=sel, t=tones, night=key.startswith("sommeil-"))}


def day_ticks(days: list[date], xs: list[float]) -> list[dict]:
    """The day of the month under each slot (16 or fewer), else Mondays or months (x_labels)."""
    if len(days) <= 16:
        return [{"x": x, "label": str(d.day)} for d, x in zip(days, xs, strict=True)]
    return x_labels(days, xs)


# ── V3 night card: one nightly signal, a dot per night, the 7-night line, the normal ──

SHORT_RUN_DAYS = 7  # (H) measures over fewer days than this show a level, not yet a trend


def joined_mean(values: list, mean: list, gap: int) -> list[dict]:
    """The mean as one line through the measured days ({"pts": [[day, mean]], "gap": bool}): between two measures the
    window only drops old ones, a staircase that says nothing. Over more than `gap` days without a measure, a run of
    its own (`gap`), drawn dashed: joined, never passed off as measured. A run of a few days (SHORT_RUN_DAYS) is flat,
    at the mean of its measures: its window was only filling up, and that drew a hook (owner's capture, 2026-12-24)."""
    pts: list[list] = [[i, m] for i, (v, m) in enumerate(zip(values, mean, strict=True)) if v is not None and m is not None]
    solid: list[list[list]] = []
    for p in pts:
        if solid and p[0] - solid[-1][-1][0] <= gap:
            solid[-1].append(p)
        else:
            solid.append([p])
    solid = [[[r[0][0], r[-1][1]], r[-1]] if 0 < r[-1][0] - r[0][0] < SHORT_RUN_DAYS else r for r in solid]
    bridges = [[a[-1], b[0]] for a, b in pairwise(solid)]
    return [{"pts": r, "gap": False} for r in solid] + [{"pts": r, "gap": True} for r in bridges]


def carried(groups: list, seen: list) -> list:
    """`groups` (each day's watch) with the days without a measure given the watch before them (the first ones, the
    watch after): a night without a measure is no change of watch, and must not cut the usual band into pieces
    (owner's capture, 2026-12-24)."""
    out, cur = [], next((g for g, v in zip(groups, seen, strict=True) if v is not None), None)
    for g, v in zip(groups, seen, strict=True):
        cur = g if v is not None else cur
        out.append(cur)
    return out


def mean_bridges(mean: list, groups: list | None) -> list[list[list]]:
    """[[[day, mean], [day, mean]]]: the ends of each stretch without a mean, on one watch: joined by a dashed line,
    never passed off as measured (as joined_mean's gaps)."""
    out, prev = [], None
    for i, m in enumerate(mean):
        if m is None:
            continue
        if prev is not None and i - prev > 1 and (groups is None or groups[i] == groups[prev]):
            out.append([[prev, _r(mean[prev])], [i, _r(m)]])
        prev = i
    return out


def _band_runs(band: list, prov: list, groups=None) -> tuple[list, list]:
    """The band split into its full and its provisional days ([(lo, hi) | None] each), every run of one kind
    carried one day into the next run of the other kind, so the two drawings meet with no gap."""
    full, temp = [None] * len(band), [None] * len(band)
    for i, b in enumerate(band):
        if not b:
            continue
        (temp if prov[i] else full)[i] = b
        if (i and band[i - 1] and bool(prov[i - 1]) != bool(prov[i])
                and (groups is None or groups[i] == groups[i - 1])):
            (temp if prov[i - 1] else full)[i] = b  # the earlier run reaches this day
    return full, temp


def night_card(key: str, days: list[date], values: list, *, band: list, prov: list, mean: list, unit: str,
               unit_long: str, name: str, digits: int = 0, min_span: float = 8, H: int = 132,
               sources=None, mean_counts=None, mean_sources=None, notes=None, daytime: bool = False,
               zero_base: bool = False, label_nights: bool = False, reference=None,
               compact: bool = False, show_source: bool = True, method_labels=None,
               mean_label: str = "moyenne 7 jours", count_word: str = "nuits", join_gap: int | None = None) -> dict:
    """One nightly signal over the days (Santé's VFC and FC de nuit cards): a
    filled dot per measured night — every one counts toward the athlete's
    usual values (owner, 2026-10-08: « Tous les relevés VFC doivent compter
    en fait »), a night without a measure draws nothing — never judged one by
    one (Buchheit 2014: ≈ 12 % night to night), the 7-day mean as a line
    wherever its rolling window is usable, including a day with no raw point.
    Missing means and source changes break the curve; an isolated mean has a
    short horizontal stroke. The athlete's usual values appear as a band (each night's:
    the 60 days up to and including it, on that night's watch): solid edges
    from 14 nights, dashed edges and a lighter fill while provisional (7 to
    13 nights, H; `band_prov`, `edge_prov_lo/hi`). With `sources`, break both
    curves and bands at watch changes. With `mean_counts`, the readout adds
    the 7-day mean and its measured-night count, distinct from the nightly value
    (`mean_label`, `count_word`: another window's, « moyenne 14 jours … (3 pesées) »).
    Readout: [« 100 ms », "", « nuit du mer. 7 au jeu. 8 · d'habitude 85–110 »]
    (« … (provisoire) » from 7 to 13 nights); the latest measured night is
    selected: its value is the card's. `min_span`: the y axis never narrower
    (noise must not look like a cliff). Context wraps on small screens so the
    band and its provisional status remain readable. With `compact`, the
    third readout slot is the date and optional source; the fourth keeps the full
    context in a disclosure. `show_source=False` removes the brand from this
    compact visible stamp only; optional `method_labels` keeps a known method
    visible even without its brand. Spoken readouts, per-point provenance and the
    boundaries between measurement series remain complete. `join_gap`, for measures some days apart (the weigh-ins):
    the mean is one line through the measured days (joined_mean) and the axis ends on round values (round_span)."""
    n = len(days)
    xs = slot_x(n)
    lo_b = [b[0] if b else None for b in band]
    hi_b = [b[1] if b else None for b in band]
    lo, hi = span_of(values + lo_b + hi_b + mean + ([reference[0]] if reference else []), min_span)
    if zero_base:
        lo = 0.0
    step = None
    if join_gap is not None:
        lo, hi, step = round_span(values + mean, min_span)
    top, bottom = 10, H - 22
    y = scale(lo, hi, top, bottom)
    yv = [y(v) for v in values]
    r, a = [], []
    label = d_long if daytime else night_label
    last = max((i for i, v in enumerate(values) if v is not None), default=None)
    for i, d in enumerate(days):
        v, b = values[i], band[i]
        detail = (f"{mean_label} : {num(mean[i], digits)} {unit} ({mean_counts[i]} {count_word})"
                  if mean[i] is not None and mean_counts is not None else None)
        if v is None:
            context = f"{label(d)} · pas de mesure"
            if detail:
                context += f" · {detail}"
                if mean_sources and mean_sources[i]:
                    context += f" · {source_label(mean_sources[i])}"
            r.append(["—", "", context])
            a.append(context.replace(" · pas de mesure", " : pas de mesure", 1))
            continue
        line, spoken = label(d), f"{label(d)} : {name} {num(v, digits)} {unit_long}"
        if sources and sources[i]:
            line += f" · {source_label(sources[i])}"
            spoken += f", {source_label(sources[i])}"
        if notes and notes[i]:
            line += f" · {notes[i]}"
            spoken += f", {notes[i]}"
        if detail:
            line += f" · {detail}"
            spoken += f", {detail}"
        if b:
            pv = bool(prov[i])
            line += f" · d'habitude {span(b[0], b[1], digits)}{' (provisoire)' if pv else ''}"
            spoken += (f", d'habitude {span_long(b[0], b[1], digits)}"
                       + (", valeurs provisoires" if pv else ""))
        if method_labels and method_labels[i] and method_labels[i] not in spoken:
            spoken += f", {method_labels[i]}"
        selected_label = ("dernière nuit mesurée" if i == last else "nuit sélectionnée") if label_nights else ""
        r.append([f"{num(v, digits)}{NBSP}{unit}", selected_label, line])
        a.append(spoken)
    if compact:
        # Keep the measurement context available in Details and in the spoken
        # readout. The visible date/source line stays short while scrubbing.
        for i, d in enumerate(days):
            stamp = selection_date(d, night=not daytime)
            if show_source and sources and sources[i] and values[i] is not None:
                stamp += f" · {source_label(sources[i])}"
            if notes and notes[i] == "journée en cours":
                stamp += " · en cours"
            word = "Dernière nuit" if i == last else "Nuit sélectionnée"
            word = (word if label_nights else "") if values[i] is not None else "Pas de mesure"
            r[i] = [r[i][0], word, stamp, r[i][2]]
    measured = sum(1 for v in values if v is not None)
    watches = carried(sources, values) if sources else None
    full, temp = _band_runs(band, prov, watches)
    mean_watches = list(mean_sources) if mean_sources is not None else (list(sources) if sources else None)
    hs = X1 / max(n, 1) / 2  # a band known on one night only spans that night's slot
    ys = {k: ([y(b[0]) if b else None for b in runs], [y(b[1]) if b else None for b in runs])
          for k, runs in (("full", full), ("prov", temp))}
    ec = {"kind": "night", "ticks": ticks_at(day_ticks(days, xs), xs), "lohi": [lo, hi], "digits": digits,
          "v": [_r(v) for v in values], "mean": [_r(v) for v in mean],
          "lo": [_r(b[0]) if b else None for b in band], "hi": [_r(b[1]) if b else None for b in band],
          "prov": [bool(p) for p in prov], "groups": watches,
          "mgroups": mean_watches,
          "ref": [reference[0], reference[1]] if reference else None, "last": last}
    few = n <= 31 or measured <= 31  # few points: each one large enough to see
    ec["dot"] = 6 if few else 4
    joined = None
    if join_gap is not None:
        joined = joined_mean(values, mean, join_gap)
        ec["step"] = step
        ec["joined"] = [{"pts": [[i, _r(v)] for i, v in run["pts"]], "gap": run["gap"]} for run in joined]
    bridges = [] if joined is not None else mean_bridges(mean, mean_watches)
    ec["bridges"] = bridges
    half = min(hs * 0.5, 3)
    return {"key": key, "n": n, "W": W, "H": H, "X1": X1, "top": top, "bottom": bottom, "ec": ec,
            "compact": compact,
            "slot": round(X1 / max(n, 1), 2),
            "band": band_polys(xs, *ys["full"], half=hs, groups=watches),
            "band_prov": band_polys(xs, *ys["prov"], half=hs, groups=watches),
            "edge_lo": paths(xs, ys["full"][0], half=hs, groups=watches),
            "edge_hi": paths(xs, ys["full"][1], half=hs, groups=watches),
            "edge_prov_lo": paths(xs, ys["prov"][0], half=hs, groups=watches),
            "edge_prov_hi": paths(xs, ys["prov"][1], half=hs, groups=watches),
            "mean": (paths(xs, [y(v) for v in mean], half=half,
                           groups=mean_sources if mean_sources is not None else sources) if joined is None else
                     " ".join(paths([xs[i] for i, _ in run["pts"]], [y(v) for _, v in run["pts"]], half=half)
                              for run in joined if not run["gap"])),
            "mean_gap": " ".join(paths([xs[i] for i, _ in run["pts"]], [y(v) for _, v in run["pts"]])
                                 for run in joined or [] if run["gap"]) or
                        " ".join(paths([xs[a[0]], xs[b[0]]], [y(a[1]), y(b[1])]) for a, b in bridges),
            "ref": {"y": y(reference[0]), "label": reference[1]} if reference else None,
            "dots": [{"i": i, "x": xs[i], "y": yv[i]} for i, v in enumerate(values) if v is not None],
            # the selected night's place, drawn by the server too (no ring in a corner before pf-viz.js moves it)
            "at": {"x": xs[last], "y": yv[last]} if last is not None else None,
            "dot_r": 2.6 if few else 1.6,
            "ticks": [{"y": y(t), "label": (num(t / 1000, 1 if t % 1000 else 0) + NNBSP + "k")
                       if abs(t) >= 1000 else num(t)}
                      for t in (nice_ticks(lo, hi, 3) if step is None else
                                [lo + k * step for k in range(round((hi - lo) / step) + 1)])],
            "xt": day_ticks(days, xs),
            "summary": f"{name}, {n} jours : {measured} mesures" if daytime else f"{name}, {n} nuits : {measured} enregistrée{'s' if measured > 1 else ''}",
            "title": name if compact else f"{name} · {n} {'jours' if daytime else 'nuits'}", **_data(xs, [yv], days, r, a, sel=last, night=not daytime)}


# ── V4 timeline: last night on a clock axis (a bar, or the hypnogram) ───────

TL_X0, TL_X1 = 60, 302  # the lane names on the left; the last hour's label centred inside the 320 width
TL_LANE, TL_GAP, TL_MAIN = 12, 6, 22
# the hypnogram's lanes, top to bottom (Garmin's sleepLevels kinds; « core » is light sleep), named as the legend
STAGE_LANES = (("Éveil", "awake"), ("Paradoxal", "rem"), ("Léger", "core"), ("Profond", "deep"))
STAGE_CLASS = {"awake": "awake", "rem": "rem", "core": "light", "deep": "deep"}  # the stages bar's colours
TL_LO, TL_HI = time(18, 0), time(14, 0)  # the axis never runs past 18:00 the evening before → 14:00


def _hour_floor(t: datetime) -> datetime:
    return t.replace(minute=0, second=0, microsecond=0)


def timeline(start: datetime, end: datetime, *, stages=None, naps=()) -> dict:
    """The night ending on `end` on a clock axis, Oura-like: one bar from
    bedtime to wake, or, for a night with real stage intervals (Garmin
    sleepLevels: [(stage, start, end)]), the hypnogram instead (lanes by
    position, each lane named, in its stage's calm colour, the one of the
    stages bar under it; no %: a shape, not a measure; Schyvens 2025; Lee
    2023). Naps (`naps`: [(start, end)] counted that morning) on
    their own lane when they fit the axis (18:00 the evening before → 14:00);
    `out` lists the others (the caller prints their times). Hours every 2 h
    under it; the times themselves are printed once, by the caller."""
    day = end.date()
    lo = datetime.combine(day - timedelta(days=1), TL_LO)
    hi = datetime.combine(day, TL_HI)
    fit = [(a, b) for a, b in naps if a and b and lo <= a and b <= hi]
    out = [(a, b) for a, b in naps if a and b and (a, b) not in fit]
    t0 = max(lo, _hour_floor(min([start] + [a for a, _ in fit]) - timedelta(minutes=30)))
    t1 = min(hi, _hour_floor(max([end] + [b for _, b in fit]) + timedelta(minutes=89)))
    span = (t1 - t0).total_seconds() or 1

    def x(t):
        return round(TL_X0 + max(0.0, min(1.0, (t - t0).total_seconds() / span)) * (TL_X1 - TL_X0), 1)

    lanes, segs, steps, main = [], [], [], None
    y = 4
    if stages:
        rows = {k: 4 + i * (TL_LANE + TL_GAP) for i, (_, k) in enumerate(STAGE_LANES)}
        lanes = [(nm, rows[k], TL_LANE) for nm, k in STAGE_LANES]
        cut = sorted((k, max(a, start), min(b, end)) for k, a, b in stages if k in rows and b > a and b > start
                     and a < end)
        cut.sort(key=lambda s: s[1])
        segs = [{"x": x(a), "w": max(round(x(b) - x(a), 1), 1.0), "y": rows[k], "k": STAGE_CLASS[k]}
                for k, a, b in cut]
        for (k0, _, _), (k1, a1, _) in zip(cut, cut[1:]):
            y0, y1 = sorted((rows[k0], rows[k1]))
            steps.append({"x": x(a1), "y0": y0 + TL_LANE / 2, "y1": y1 + TL_LANE / 2})
        y = 4 + len(STAGE_LANES) * (TL_LANE + TL_GAP)
    else:
        lanes = [("nuit", y, TL_MAIN)]
        main = {"x": x(start), "w": max(round(x(end) - x(start), 1), 2.0), "y": y, "h": TL_MAIN}
        y += TL_MAIN + TL_GAP
    nap_bars = []
    if fit:
        lanes.append(("sieste", y, TL_LANE))
        nap_bars = [{"x": x(a), "w": max(round(x(b) - x(a), 1), 2.0), "y": y, "h": TL_LANE} for a, b in fit]
        y += TL_LANE + TL_GAP
    ticks = []
    t = t0 + timedelta(hours=(t0.hour % 2))  # even hours
    while t <= t1:
        ticks.append({"x": x(t), "label": f"{t.hour:02d}:00", "min": round((t - t0).total_seconds() / 60, 1)})
        t += timedelta(hours=2)
    H = y + 14

    def m(t):  # minutes from the axis' start, for the ECharts drawing (static/js/sante-charts.js)
        return round(max(0.0, min(span, (t - t0).total_seconds())) / 60, 1)

    names = [nm for nm, _, _ in lanes]
    ec: dict = {"span": round(span / 60, 1), "lanes": names, "t0": t0.hour * 60 + t0.minute,
                "ticks": [[k["min"], k["label"]] for k in ticks], "segs": []}
    if stages:
        ec["segs"] = [[m(a), m(b), names.index(nm), STAGE_CLASS[k]] for k, a, b in cut
                      for nm, kk in STAGE_LANES if kk == k]
    elif main:
        ec["segs"] = [[m(start), m(end), 0, "night"]]
    if fit:
        ec["segs"] += [[m(a), m(b), names.index("sieste"), "nap"] for a, b in fit]
    return {"W": W, "H": H, "X0": TL_X0, "X1": TL_X1, "lanes": lanes, "main": main, "segs": segs, "steps": steps,
            "naps": nap_bars, "out": out, "ticks": ticks, "base": y - TL_GAP + 2, "stages": bool(stages),
            "lane_h": TL_LANE, "ec": ec}


# ── C1 intensity profile: one training session's structure as blocks (Coaching) ─

PROFILE = (320, 60)  # viewBox
PROFILE_LEVEL = {1: 0.3, 2: 0.5, 3: 0.8, 4: 1.0}  # a block's height by its level of intensity
PROFILE_GAP = 2


def intensity_profile(structure: dict | None) -> dict | None:
    """A session drawn across its time: one block per step (warm-up, each effort, each recovery, cool-down), its
    width its minutes, its height its level (1 very easy … 4 fast). {W, H, blocks: [{x, y, w, h, level, part}],
    aria}; None without steps. The words stay the caller's: no number is printed in the drawing."""
    segs: list[tuple[float, int, str]] = []
    said: list[str] = []
    for step in (structure or {}).get("steps") or []:
        kind, level = step.get("t"), int(step.get("level") or 2)
        if kind == "bloc":
            reps = int(step.get("reps") or 0)
            effort, recov = float(step.get("effort") or 0), float(step.get("recup") or 0)
            if step.get("parts"):  # efforts chained, a distance, a typed pace (coaching_plan.custom_session)
                from app.services import coaching_plan as cp

                segs += [(m, lvl, "recup" if rest else "effort") for m, lvl, rest in cp.run_of(step)]
                said.append(f"{reps} fois " + ", puis ".join(cp.effort_said(p) for p in step["parts"]))
                continue
            for i in range(reps):
                segs.append((effort, level, "effort"))
                if i < reps - 1 and recov > 0:
                    segs.append((recov, 1, "recup"))
            said.append(f"{reps} fois {_spoken(effort)} d’effort"
                        + (f", {_spoken(recov)} de récupération" if recov > 0 else ""))
        elif step.get("min"):
            segs.append((float(step["min"]), level, kind or "continu"))
            word = {"echauffement": "échauffement", "retour": "retour au calme", "recup": "récupération",
                    "course": "course"}.get(kind, "effort continu")
            m = float(step["min"])
            said.append(f"{word} {hm_long(m) if m == int(m) else _spoken(m)}")
    total = sum(m for m, _, _ in segs)
    if total <= 0:
        return None
    width, height = PROFILE
    room = width - PROFILE_GAP * (len(segs) - 1)
    x, blocks = 0.0, []
    for minutes, level, part in segs:
        w = room * minutes / total
        h = round(height * PROFILE_LEVEL.get(level, 0.5), 1)
        blocks.append({"x": round(x, 1), "y": round(height - h, 1), "w": round(max(w, 1), 1), "h": h, "level": level,
                       "part": part})
        x += w + PROFILE_GAP
    return {"W": width, "H": height, "blocks": blocks, "aria": "Profil de la séance : " + ", ".join(said) + "."}
