"""Coaching: the calendar the page draws (docs/coaching.md › « Les écrans »), from a plan in sync (coaching.State).

Owner, 2–4 Dec 2026: « C'est pas utilisable pour un humain on ne comprend pas ce qu'on doit faire », « Le mieux est
d'avoir un calendrier peut être global par mois où on affiche les séances prévues, les effectuées avec un graph de la
séance dans chaque case », « ou par semaine sinon selon ce qui est le mieux en terme d'ux ». The rule since: every
element says what it is and what to do, in the fewest words that still do that — no bare icon, no unlabeled number,
no state word that needs explaining.

What this module gives the template (`page`):
- `head`: « J‑176 · MaaXi 26 · 12h49 » (coaching_view.header);
- `strip`: the plan at a glance — one bar per week as tall as its planned time, the current week and the tallest
  labelled with their hours, the phases present under it as a one-line legend of their names (their dates and how
  the volume evolves — `volume_line` — are in « Modifier mon plan » › « Comment mon plan est écrit »: owner, 6 Dec 2026);
- `week` and `month`: the same days twice — the week shown (seven days, each with its sessions in full: what is
  planned with its targets, what was done) and the month shown (Monday-to-Sunday rows, each week's « Base · 3h59 /
  8h15 » and the one sentence of an automatic change). The page shows one of them (CSS: the month on wide screens,
  the week on phones, the athlete's choice remembered on the device);
- `detail`: the day chosen — « Prévu » (one line per block with its concrete targets), « Fait » (the real run, its
  laps drawn, the comparison in one sentence, what the plan changed by itself), « Ressenti » (five labelled
  levels), the actions as words, and « Je ne suis pas disponible ce jour ».
Every string is made here. A follower (the person who follows the plan) reads the same calendar without the
heart-rate targets, the health words, the agenda's reasons or the ressenti's buttons.

A session done with a run has ONE page, the activity's (owner, 23 Dec 2026): its card and its block in the calendar
open `/activity/{id}`, where `activity_card` gives what was planned, what it changed, the ressenti and the note.
"""
import calendar as _cal
from datetime import date, timedelta

from app.services import activity_laps
from app.services import coaching as co
from app.services import coaching_pace as pace
from app.services import coaching_picture
from app.services import coaching_plan as cp
from app.services import coaching_runs as runs_
from app.services import coaching_view as cv
from app.services import race_prep as rp
from app.services import session_result
from app.services import strength
from app.services import viz
from app.services.viz import JOURS, JOURS_L, MOIS, MOIS_L, NBSP, NNBSP, hm, hm_long

VUES = ("semaine", "mois")
GRAPH_W, GRAPH_H = 100, 24  # a mini-graph's viewBox (stretched to its cell: preserveAspectRatio none)
GRAPH_GAP = 1.6
STRIP_WEEKS = 30  # the strip: 30 weeks at most (its bars stay a finger wide at 320 px)
SAME = 0.05  # choix pratique: a run within 5 % of the planned time is « la durée prévue », said as such
PHASE_CLASS = {"base": "base", "progression": "base", "entretien": "base", "specifique": "specifique",
               "affutage": "affutage"}
PHASE_WORD = {"base": "Base", "progression": "Progression", "entretien": "Entretien", "specifique": "Spécifique",
              "affutage": "Affûtage"}
KIND_WORD = {cp.FOOTING: "Footing", cp.LONG: "Sortie longue", cp.QUALITY: "Séance", cp.HILLS: "Côtes",
             cp.RECUP: "Récup", cp.RACE: "Course"}
STEP_WORD = {"echauffement": "Échauffement", "retour": "Retour au calme", "recup": "Récup entre les blocs"}
# « Construire la séance »: what its selects offer (services/coaching_plan › CUSTOM_*)


def short_dur(minutes: float) -> str:
    """A step's duration: 8 → « 8 min », 0.5 → « 30 s », 1.5 → « 1 min 30 » (non-breaking)."""
    return cp.secs(minutes * 60).replace(" ", NBSP)


BUILD_LEVELS = {2: "Facile (endurance)", 3: "Soutenu (seuil)", 4: "Vite (VMA, PMA à vélo)"}
KIND_CHOICE = {cp.QUALITY: "Séance intense"}  # a type to pick: « Séance » alone says nothing beside « Footing »
BUILD_OPTIONS = {
    "kinds": [(k, KIND_CHOICE.get(k, cp.KINDS[k])) for k in co.BUILT_KINDS],
    "levels": [(n, BUILD_LEVELS[n]) for n in cp.CUSTOM_LEVELS],
    "reps": list(range(cp.CUSTOM_REPS[0], cp.CUSTOM_REPS[1] + 1)),
    "efforts": [(x, cp.secs(x)) for x in cp.CUSTOM_EFFORTS],
    "distances": [(f"m{x}", f"{x}{NBSP}m") for x in cp.CUSTOM_DISTANCES],  # an effort as a distance (« 8 × 400 m »)
    "offered": [str(x) for x in cp.CUSTOM_EFFORTS] + [f"m{x}" for x in cp.CUSTOM_DISTANCES],
    "recups": [(x, cp.secs(x) if x else "Aucune") for x in cp.CUSTOM_RECUPS],
    "rests": list(cp.CUSTOM_RECUPS), "secs": cp.secs,
    "ends": [(x, hm(x) if x else "Aucun") for x in cp.CUSTOM_ENDS],
    "blocs": list(range(1, cp.CUSTOM_BLOCS + 1)),
}
WORD_BY_KEY = {"seuil": "Seuil", "fartlek": "Fartlek", "intervalles": "Intervalles", "cotes_courtes": "Côtes",
               "cotes_longues": "Côtes", "rappels": "Rappels", "v_seuil": "Seuil vélo", "v_pma": "PMA vélo",
               "v_montees": "Montées", "v_rappels": "Rappels vélo"}  # a quality session in one word (a day's cell)
session_name = cv.session_name


def _join(text: str) -> str:
    """A range never broken at its dash (« 112–148 bpm » stays whole)."""
    return text.replace("–", "\u2060–\u2060")
WARM_FEEL = "Très facile, pour te chauffer."
COOL_FEEL = "Très facile, pour finir."
REST_WORD = "Repos"
OFF_WORD = "Indispo"
EXTRA_WORD = "Hors plan"
EXTRA_TITLE = "Sortie hors plan"
NOTHING_PLANNED = "Rien ce jour-là"
OUTSIDE_WORD = "Hors phase"
FIXED_LINE = "Son contenu est le tien"
SHORT_HR = "cardio : trop court, à la sensation"


# ── small words ─────────────────────────────────────────────────────────────

def short(minutes: float) -> str:
    """A cell's duration, short: « 55′ », « 1h35 », « 2h »."""
    return cv.tile_label(minutes)


def span(first: date, last: date) -> str:
    """« 8 déc. – 15 févr. »."""
    return f"{first.day}{NBSP}{MOIS[first.month - 1]} – {last.day}{NBSP}{MOIS[last.month - 1]}"


def day_long(day: date) -> str:
    """« mercredi 2 décembre »."""
    return f"{JOURS_L[day.weekday()]} {day.day} {MOIS_L[day.month - 1]}"


def day_title(day: date, today: date) -> str:
    """The detail's heading: « Aujourd’hui · mercredi 2 décembre », else « Mercredi 2 décembre »."""
    text = day_long(day)
    if day == today:
        return f"Aujourd’hui · {text}"
    if day == today + timedelta(days=1):
        return f"Demain · {text}"
    if day == today - timedelta(days=1):
        return f"Hier · {text}"
    return text[:1].upper() + text[1:]


def month_title(first: date) -> str:
    return f"{MOIS_L[first.month - 1].capitalize()} {first.year}"


def week_title(monday: date) -> str:
    """« 30 nov. – 6 déc. » (« Semaine | Mois » right above already says it is a week; owner, 6 Dec 2026: « Il faut
    alléger la partie coaching »)."""
    sunday = monday + timedelta(days=6)
    return f"{monday.day}{NBSP}{MOIS[monday.month - 1]} – {sunday.day}{NBSP}{MOIS[sunday.month - 1]}"


def first_of(day: date) -> date:
    return day.replace(day=1)


def add_months(first: date, k: int) -> date:
    y, m = divmod(first.month - 1 + k, 12)
    return date(first.year + y, m + 1, 1)


def month_days(first: date) -> list[date]:
    """The Mondays-to-Sundays that cover the month (its first and last weeks complete)."""
    last = first.replace(day=_cal.monthrange(first.year, first.month)[1])
    start, end = cp.monday_of(first), cp.monday_of(last) + timedelta(days=6)
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


# ── the mini-graphs: a session's structure planned, a run's laps done ──────

GRAPH_LAPS = 4  # choix pratique: under four laps a run draws no shape (one plain block)


def planned_graph(structure: dict | None) -> dict | None:
    """The session's structure (viz.intensity_profile: warm-up, efforts, recoveries, cool-down), on the cells'
    scale: {blocks: [{x, y, w, h, level}]} in a GRAPH_W × GRAPH_H box."""
    profile = viz.intensity_profile(structure)
    if profile is None:
        return None
    sx, sy = GRAPH_W / profile["W"], GRAPH_H / profile["H"]
    return {"blocks": [{"x": round(b["x"] * sx, 2), "y": round(b["y"] * sy, 2), "w": round(max(b["w"] * sx, 0.8), 2),
                        "h": round(b["h"] * sy, 2), "level": b["level"]} for b in profile["blocks"]],
            "aria": profile["aria"]}


def laps_graph(laps) -> dict | None:
    """A run as its laps drew it (activity_laps: one bar per lap, its width its time, its height its pace above a
    floor taken from the run itself; the efforts marked) on the cells' scale; None under GRAPH_LAPS laps with a
    pace — the cell then draws a plain block (owner, 10 Dec 2026, a 9-min run of three laps drawn as one white
    slab: « Ça ne s'affiche pas très bien » — the heights are relative to the run itself, so two or three laps
    only exaggerate their difference and draw no shape)."""
    rows = []
    for lap in laps if isinstance(laps, list) else []:
        lap = lap if isinstance(lap, dict) else {}
        t, d = activity_laps._n(lap.get("moving_time")), activity_laps._n(lap.get("distance"))
        rows.append((t, d / t if t and d else 0.0))
    drawn = [(t, v) for t, v in rows if t and v]
    if len(drawn) < GRAPH_LAPS:
        return None
    vmax, vmin = max(v for _, v in drawn), min(v for _, v in drawn)
    floor = min(vmin * activity_laps.FLOOR_SLOW, vmax * activity_laps.FLOOR_FAST)
    total = sum(t for t, _ in drawn)
    mean = sum(t * v for t, v in drawn) / total
    gap = min(GRAPH_GAP, GRAPH_W * 0.3 / len(drawn))
    room = GRAPH_W - gap * (len(drawn) - 1)
    x, blocks = 0.0, []
    for t, v in drawn:
        w = room * t / total
        h = round(max(2.0, GRAPH_H * (v - floor) / max(vmax - floor, 1e-9)), 2)
        blocks.append({"x": round(x, 2), "y": round(GRAPH_H - h, 2), "w": round(max(w, 0.8), 2), "h": h,
                       "effort": v >= mean * activity_laps.EFFORT})
        x += w + gap
    return {"blocks": blocks}


def run_graph(run, laps) -> dict:
    """A run in its cell: its laps when someone pressed « lap » (or a session set them), else one plain block — the
    kilometres a watch cuts by itself are no structure (owner, 23 Dec 2026: « pourquoi il y a un découpage par km
    alors que je n’ai jamais appuyé sur le lap »; activity_laps.auto_laps)."""
    pieces = len(getattr(run, "pieces", ()) or (run.id,))
    return (None if activity_laps.auto_laps(laps, pieces) else laps_graph(laps)) or block_graph()


def block_graph() -> dict:
    """A run without laps: one plain block (nothing is invented of its structure)."""
    return {"blocks": [{"x": 0, "y": GRAPH_H * 0.45, "w": GRAPH_W, "h": GRAPH_H * 0.55, "effort": False}],
            "plain": True}


# ── « Prévu »: one line per block, with its concrete targets ────────────────

def _hr_level(level: int, reference: float | None, fast_bloc: bool = False) -> tuple[int, int] | None:
    """A level's heart-rate range in bpm (the app's zones; « vite » efforts of 3 min or more: 90–95 % of the
    maximum), None without a known maximum."""
    if not reference:
        return None
    if fast_bloc:
        lo, hi = (int(-(-reference * p // 100)) for p in cp.HR_FAST)
        return lo, hi
    rows, zones = cv.hr_rows(reference), cp.HR_ZONES.get(level)
    if not rows or not zones:
        return None
    return rows[zones[0] - 1]["low"], rows[zones[1] - 1]["high"]


def _bpm(hr: tuple[int, int]) -> str:
    return f"{hr[0]}–{hr[1]}{NNBSP}bpm"


def _easy_pace(critical, climb: bool) -> str | None:
    if critical is None or climb:
        return None
    return f"pas plus vite que {cv.pace_label(pace.easy_cap(critical))}{NNBSP}/km"


DENSE_FROM = 4  # choix pratique: from four efforts chained (a pyramid), one line says them all; the drawing shows each


def _size(p: dict) -> str:
    return f"{int(p['m'])}{NBSP}m" if p.get("m") else short_dur(p["s"] / 60)


def _span(values: list[float], say) -> str:
    return say(min(values)) if min(values) == max(values) else f"{say(min(values))} à {say(max(values))}"


def _part_aim(p: dict, kind: str, critical, reference) -> tuple[list[str], tuple[int, int] | None, float | None]:
    """One effort's targets, its heart-rate range and the s/km it is run at: the pace typed (and the time a
    distance is run in), else its level's band as for the plan's own blocks."""
    level = int(p.get("level") or 3)
    fast = level >= 4
    targets: list[str] = []
    per_km = None
    if kind == cp.HILLS:
        targets.append("en côte, à l’effort")
    elif p.get("pace"):
        per_km = float(p["pace"])
        targets.append(f"{cp.pace_said(per_km)}{NNBSP}/km")
        if p.get("m"):
            targets.append(f"en {cp.clock(p['s'])}".replace(" ", NBSP))
    elif critical is not None and level >= 3:
        lo, hi = pace.vo2max(critical) if fast else pace.threshold(critical)
        targets.append(f"{cv.pace_range(lo, hi)}{NNBSP}/km")
        per_km = (lo + hi) / 2
    elif critical is not None:
        per_km = pace.easy_cap(critical)
        targets.append(f"pas plus vite que {cv.pace_label(per_km)}{NNBSP}/km")
    hr = None
    if p["s"] / 60 < cp.LAG_MIN:
        targets.append(SHORT_HR)
    else:
        hr = _hr_level(4, reference, fast_bloc=True) if fast else _hr_level(level, reference)
        if hr:
            targets.append(f"{_bpm(hr)} en fin d’effort" if fast else _bpm(hr))
    return targets, hr, per_km


def _chain_lines(lines: list[dict], step: dict, kind: str, critical, reference) -> float | None:
    """The lines of a block whose efforts are chained, or are a distance or a typed pace: one per effort — « 8 ×
    150 m », « puis 600 m », each with its targets —, its recovery after it; from DENSE_FROM efforts, one line for
    them all. Returns the km run at the targets, None when an effort has no pace."""
    parts, reps = cp.parts_of(step), int(step.get("reps") or 0)
    way = "en descente" if kind == cp.HILLS else "trot"
    trot = pace.easy_cap(critical) + 60 if critical is not None else None  # (H) as plan_lines': a minute slower
    km, paced = 0.0, True
    aims = [_part_aim(p, kind, critical, reference) for p in parts]
    for i, (p, (_t, _hr, per_km)) in enumerate(zip(parts, aims, strict=True)):
        last = i == len(parts) - 1
        if per_km:
            km += reps * (p["m"] / 1000 if p.get("m") else p["s"] / per_km)
        else:
            paced = False
        if p.get("recup") and trot:
            km += (reps - 1 if last else reps) * p["recup"] / trot
    if len(parts) >= DENSE_FROM:
        targets: list[str] = []
        typed = [float(p["pace"]) for p in parts if p.get("pace")]
        if kind == cp.HILLS:
            targets.append("en côte, à l’effort")
        elif len(typed) == len(parts):
            targets.append(f"{_span(typed, cp.pace_said).replace(' à ', '–')}{NNBSP}/km")
        else:  # the band of its hardest effort
            top = max(zip(parts, aims, strict=True), key=lambda x: int(x[0].get("level") or 3))[1][0]
            targets += [t for t in top[:1] if t.endswith("/km")]
        hr = max((a[1] for a in aims if a[1]), default=None)
        targets.append(_bpm(hr) if hr else SHORT_HR)
        metres = [p["m"] for p in parts if p.get("m")]
        dur = (_span(metres, lambda m: f"{int(m)}{NBSP}m") if len(metres) == len(parts) else
               _span([p["s"] / 60 for p in parts], short_dur) if not metres else "")
        lines.append({"what": f"{reps} × {len(parts)}{NBSP}efforts", "dur": dur, "targets": targets, "effort": True,
                      "level": int(step.get("level") or 3), "hr": hr})
        rests = [p["recup"] / 60 for p in parts if p.get("recup")]
        if rests:
            lines.append({"what": "Récup", "dur": _span(rests, short_dur), "targets": [way], "level": 1})
        return km if paced else None
    for i, (p, (targets, hr, _per_km)) in enumerate(zip(parts, aims, strict=True)):
        last = i == len(parts) - 1
        lines.append({"what": f"puis {_size(p)}" if i else f"{reps} × {_size(p)}", "dur": "", "targets": targets,
                      "effort": True, "level": int(p.get("level") or 3), "hr": hr})
        if p.get("recup") and (not last or reps > 1):
            lines.append({"what": "Récup", "dur": short_dur(p["recup"] / 60), "targets": [way], "level": 1})
    return km if paced else None


def plan_lines(row, *, critical=None, reference=None, goal: cp.Goal | None = None, ftp: float | None = None) -> dict:
    """« Prévu » as a small table: {lines: [{what, dur, targets: [str]}], total, distance, feel, fixed}.
    Each line one block of the session — « Échauffement · 15 min · pas plus vite que 5:40 /km · 120–150 bpm »,
    « 6 × 3 min · 4:05–4:15 /km · 171–181 bpm en fin d'effort », « Récup · 2 min · trot », « Retour au calme ·
    10 min » —; every number labelled; `level` and `hr` (its bpm range) for the drawing (coaching_picture); the feel only when no number exists. The paces from the athlete's critical
    speed (coaching_pace), never on a climb (« à l'effort »); the heart rate from their maximum (None: a follower's
    page, or no known maximum). `distance`: the time at the target paces, when every block has one (on the flat)."""
    structure = row.structure or {}
    kind, minutes = row.kind, row.minutes
    bike = cp.is_bike(structure)  # a ride: watts from the FTP, never a pace (docs/coaching.md › « Le vélo »)
    if bike:
        critical = None
    if cp.is_event(structure):  # the group's own content: what it counts as, nothing to aim at
        return {"lines": [{"what": cp.title(kind, structure), "dur": f"environ {hm(minutes)}",
                           "targets": [cp.describe(kind, structure)]}],
                "total": hm(minutes), "distance": None, "feel": None, "fixed": True}
    if cp.is_fixed(structure) or cp.is_declared(structure):
        return {"lines": [{"what": cp.title(kind, structure), "dur": hm(minutes),
                           "targets": [FIXED_LINE + (f" · {structure['note']}" if structure.get("note") else "")]}],
                "total": hm(minutes), "distance": None, "feel": None, "fixed": True}
    climb = cv.climb_of(row)
    # a target set by the AI adjustment (services/plan_ai: structure « cible », inside the athlete's own bands):
    # « Prévu » prints it for the session's own effort; its heart rate only where one is shown (never to a follower)
    cible = structure.get("cible") or {}
    aim_pace: tuple[float, ...] | None = tuple(int(x) for x in cible["pace"]) if len(cible.get("pace") or ()) == 2 else None
    aim_hr = tuple(int(x) for x in cible["hr"]) if len(cible.get("hr") or ()) == 2 else None
    blocs = any(st.get("t") == "bloc" for st in structure.get("steps") or [])
    if kind == cp.FOOTING and not blocs and critical is not None and not aim_pace \
            and cp.main_level(kind, structure) == 3:  # a footing a person made « soutenu »: the threshold's pace
        aim_pace = pace.threshold(critical)
    lines: list[dict] = []
    km, timed = 0.0, True
    if kind == cp.RACE:
        targets = []
        t = cv.target(kind, structure, critical=critical, goal=goal)
        for v in (t or {}).get("vals", []):
            targets.append(f"allure {v['value']}{NNBSP}/km")
        time = cv.goal_time(goal) if goal is not None else None
        if time:
            targets.insert(0, f"{time['word'].lower()} {time['label']}")
        return {"lines": [{"what": goal.name if goal and goal.name else "Course", "dur": "", "targets": targets}],
                "total": time["label"] if time else "", "distance": None, "feel": None if targets else
                cv.feel(kind, structure), "fixed": False}
    for step in structure.get("steps") or []:
        t = step.get("t")
        level = int(step.get("level") or 2)
        hr = None
        if t == "bloc" and step.get("parts") and not bike:
            run_km = _chain_lines(lines, step, kind, critical, reference)
            if run_km is None:
                timed = False
            else:
                km += run_km
        elif t == "bloc":
            reps, effort, recov = int(step.get("reps") or 0), float(step.get("effort") or 0), float(step.get("recup") or 0)
            targets = []
            fast = level >= 4
            seconds = None
            watts = cv.power_range(level, ftp) if bike else None
            if watts:
                targets.append(f"{watts}{NNBSP}W")
            if kind == cp.HILLS:
                targets.append("en montée" if bike else "en côte, à l’effort")
            elif aim_pace:  # the AI adjustment's target (services/plan_ai), in place of the band's
                targets.append(f"{cv.pace_range(*aim_pace)}{NNBSP}/km")
                seconds = sum(aim_pace) / 2
            elif critical is not None and level >= 3:
                lo, hi = pace.vo2max(critical) if fast else pace.threshold(critical)
                targets.append(f"{cv.pace_range(lo, hi)}{NNBSP}/km")
                seconds = (lo + hi) / 2
            if effort < cp.LAG_MIN:
                targets.append(SHORT_HR)
            else:
                hr = _hr_level(4, reference, fast_bloc=True) if fast else _hr_level(level, reference)
                if aim_hr and reference:
                    hr = (aim_hr[0], aim_hr[1])
                if hr:
                    targets.append(f"{_bpm(hr)} en fin d’effort" if fast else _bpm(hr))
            lines.append({"what": f"{reps} × {short_dur(effort)}", "dur": "", "targets": targets,
                          "effort": True, "level": level, "hr": hr})
            if seconds:
                km += reps * effort * 60 / seconds
            else:
                timed = False
            if reps > 1 and recov > 0:
                way = "en descente" if kind == cp.HILLS else "en roue libre ou souple" if bike else "trot"
                lines.append({"what": "Récup", "dur": short_dur(recov), "targets": [way], "level": 1})
                easy_s = pace.easy_cap(critical) + 60 if critical is not None else None  # (H) a trot: a minute slower
                if easy_s:
                    km += (reps - 1) * recov * 60 / easy_s
        elif step.get("min"):
            m = float(step["min"])
            of = cp.FOOTING if blocs else kind  # the easy running left beside the efforts of a longer session
            word = STEP_WORD.get(t) or (cp.KINDS_BIKE.get(of, "Vélo") if cp.is_bike(structure) else
                                        KIND_WORD.get(of, "Footing"))
            targets = []
            main = t not in STEP_WORD and not blocs  # the session's own effort, not its warm-up nor its cool-down
            easy = _easy_pace(critical, bool(climb)) if level <= 2 else None
            watts = cv.power_range(min(level, 3), ftp) if bike else None
            if watts:
                targets.append(f"au plus {watts}{NNBSP}W" if level <= 1 else f"{watts}{NNBSP}W")
            if main and aim_pace:  # the AI adjustment's target, in place of the band's
                easy = None
                targets.append(f"{cv.pace_range(*aim_pace)}{NNBSP}/km")
            if easy:
                targets.append(easy)
            elif climb and kind == cp.LONG:
                targets.append(f"à l’effort, vise {viz.dplus(climb)}")
            hr = _hr_level(min(level, 3), reference)
            if main and aim_hr and reference:
                hr = (aim_hr[0], aim_hr[1])
            if hr:
                targets.append(_bpm(hr))
            if not targets:
                targets.append(WARM_FEEL if t == "echauffement" else COOL_FEEL if t == "retour" else
                               cp.FEEL[level] if blocs else cv.feel(kind, structure))
            lines.append({"what": word, "dur": hm(m) if m == int(m) else short_dur(m), "targets": targets,
                          "level": level, "hr": hr})
            if easy:
                km += m * 60 / pace.easy_cap(critical)
            elif main and aim_pace:
                km += m * 60 / (sum(aim_pace) / 2)
            else:
                timed = False
    distance = f"≈{NNBSP}{viz.fr_num(km, 1)}{NNBSP}km" if timed and km > 0 and critical is not None else None
    for line in lines:
        line["targets"] = [_join(t) for t in line["targets"]]
    return {"lines": lines, "total": hm(minutes), "distance": distance, "feel": None, "fixed": False}


# ── the strip: the plan at a glance ─────────────────────────────────────────

def _planned_by_week(state: co.State) -> dict[date, int]:
    out: dict[date, int] = {}
    for r in co.own_rows(state.plan, state.rows):  # a ride added to a running plan is not in its weeks
        if r.status != co.CANCELLED and r.kind != cp.RACE:
            out[cp.monday_of(r.day)] = out.get(cp.monday_of(r.day), 0) + co.planned_minutes(r)
    return out


def _phase(monday: date, state: co.State) -> str:
    if monday < state.plan.start_monday:
        return ""
    key = cp.phase_of(monday, state.inputs)
    return "" if key == "apres" else key


def volume_line(state: co.State) -> str | None:
    """How the volume evolves, from the plan itself: « De 3h00 à 8h15 par semaine ; une semaine plus légère sur
    quatre. », and — when it stops rising before the taper — why, in plain words: the ceiling for the race, else the
    running days and the long run's cap that hold the week (« Plafonné à 8h35 : trois jours de course, sortie
    longue de 3h30 au plus. »). None without two weeks to compare."""
    planned = _planned_by_week(state)
    weeks = sorted(m for m in planned if m >= state.plan.start_monday and _phase(m, state) not in ("affutage", "")
                   and planned[m] > 0)
    if len(weeks) < 2:
        return None
    gen = {w.monday: w for w in state.weeks}
    light = {m for m in weeks if gen.get(m) is not None and gen[m].light}
    loading = [m for m in weeks if m not in light]
    lo, hi = planned[weeks[0]], max(planned[m] for m in weeks)
    hold = cp.rule_set(state.inputs) == cp.HOLD
    if hold or hi - lo < cp.STEP:
        text = f"{hm(hi)} par semaine, le même volume chaque semaine."
        return rp.fr(text) or text
    text = f"De {hm(lo)} à {hm(hi)} par semaine"
    if light:
        text += " ; une semaine plus légère sur quatre"
    text += "."
    top = [m for m in loading if planned[m] >= hi - cp.STEP]
    if len(top) >= 3:  # it stops rising: why
        more = cp.doses_at(state.inputs, top[-1])
        ceiling = cp.ceiling_of(state.inputs, state.inputs.base, more)
        days = len(cp.days_used(state.inputs))
        cap = cp.long_cap_of(state.inputs)
        if hi >= ceiling - cp.STEP:
            race = state.goal
            holds = cp.week_holds(state.inputs)
            if holds is not None and holds <= ceiling and (state.inputs.peak or state.inputs.weekday):
                why = "ce que tes jours de course tiennent"
                if limit := cp.weekday_of(state.inputs):
                    why += f", {hm(limit)} au plus du lundi au vendredi"
            elif state.inputs.peak:
                why = "le pic que tu as choisi"
            elif race.race_day is not None and race.race_minutes:
                why = f"le plafond pour une course de {hm(race.race_minutes)}"
            else:
                why = "le plafond sans course, une fois et demie ton volume de départ"
            if more and not state.inputs.peak:
                why += ", relevé après un bloc sans progrès net"
        else:
            longest = max((s.minutes for m in top if m in gen for s in gen[m].sessions if s.kind == cp.LONG),
                          default=0)
            words = {2: "deux", 3: "trois", 4: "quatre", 5: "cinq", 6: "six", 7: "sept"}
            if longest and longest >= cap:
                why = f"{words.get(days, str(days))} jours de course, sortie longue de {hm(cap)} au plus"
            else:
                why = (f"{words.get(days, str(days))} jours de course, aucune séance plus de 10 % au-dessus de ta "
                       f"plus longue sortie du mois")
        text += f" Plafonné à {hm(hi)} : {why}."
    return rp.fr(text) or text


def merge_events(page: dict, state: co.State) -> None:
    """An event the plan counts as the day's session is one thing: its session carries its name, its hour and the way to
    its page, and the event is not drawn a second time (owner, 25 Dec 2026: « C’est quoi la sortie 1h ? », above
    « Pouet », the same outing). A session of before, without the event's name, leaves the event as it was."""
    holders: dict[tuple[str, int], int] = {}
    for r in state.rows:
        said = r.structure or {}
        if r.status != co.CANCELLED and cp.is_event(said) and said.get("name") and said.get("event"):
            holders[(r.day.isoformat(), said["event"])] = r.id
    held: dict[int, dict] = {}
    for iso, events in page["events"].items():
        for e in events:
            sid = holders.get((iso, e["id"]))
            e["counted"] = sid is not None
            if sid is not None:
                held[sid] = e
    cells = page["week"]["days"] + [c for row in page["month"]["rows"] for c in row["days"]]
    for item in (i for c in cells for i in c["entries"] if i["type"] == "session" and i["id"] in held):
        item["event"] = held[item["id"]]
    for s in page["detail"]["sessions"]:
        s["event"] = held.get(s["id"])
        if s["event"] and not s["href"]:  # a run's card opens its activity: the event keeps its own line beside it
            s["event"]["in_session"] = True


def mark_events(page: dict, state: co.State, road: dict[str, list[dict]], link: bool) -> None:
    """The events of the plan's weeks, on what the page shows already (owner, 25 Dec 2026: « Comment voir facilement
    les événements objectifs etc sans surcharger »): a dot on their week's bar, named in its bubble and its label; and
    `upnext`, the nearest thing to come before the goal, an event or a race on the way, in one line."""
    bars = {b["monday"]: b for b in (page.get("strip") or {}).get("bars", [])}
    for iso, events in road.items():
        bar = bars.get(cp.monday_of(date.fromisoformat(iso)).isoformat())
        for e in events:
            if bar is not None and e["title"] not in bar.setdefault("events", []):
                bar["events"].append(e["title"])
                bar["tip"] += f" · {e['title']}"
                bar["aria"] += f", {e['kind_label'].lower()} {e['title']}"
    today = state.clock.today
    ahead = [(date.fromisoformat(iso), e["title"], f"/coaching/evenements/{e['id']}" if link else None, "event")
             for iso, events in road.items() for e in events if date.fromisoformat(iso) >= today]
    ahead += [(r.day, cp.race_name(r.structure) or "Course", None, "race") for r in state.rows
              if r.kind != cp.RACE and cv.is_race(r.kind, r.structure) and r.status == co.PLANNED and r.day >= today]
    day, title, href, kind = min(ahead, key=lambda a: a[0], default=(None, None, None, None))
    page["upnext"] = None if day is None else {
        "title": title, "kind": kind, "when": "aujourd’hui" if day == today else f"{JOURS[day.weekday()]} {day.day} {MOIS[day.month - 1]}",
        "left": f"J-{(day - today).days}" if day > today else None,
        "href": href or f"{page.get('base') or '/coaching'}?jour={day.isoformat()}"}


def strip(state: co.State, shown: set[date], selected: date | None = None) -> dict | None:
    """Every week of the plan a bar as tall as its planned time (against the plan's biggest week), coloured by its
    phase; the current week marked « cette semaine »; the tallest and the current one labelled with their hours;
    the race's week; under it the legend of the phases present, each with its span; `shown`: the Mondays the
    calendar shows (their bars marked); `selected`: the Monday of the week the calendar opened (its bar outlined, so a
    tap on a bar shows which week is open — owner, 17 Dec 2026). Each bar is the address of its week."""
    first, last = cv.bounds(state)
    last = max([last] + [w.monday for w in state.weeks])
    m0 = cp.monday_of(state.clock.today)
    n = (last - first).days // 7 + 1
    if n > STRIP_WEEKS:
        first = min(m0, last - timedelta(weeks=STRIP_WEEKS - 1))
        n = (last - first).days // 7 + 1
        if n > STRIP_WEEKS:
            last, n = first + timedelta(weeks=STRIP_WEEKS - 1), STRIP_WEEKS
    mondays = [first + timedelta(weeks=i) for i in range(n)]
    planned = _planned_by_week(state)
    if not any(planned.get(m) for m in mondays):
        return None
    # planned against done (owner, 20 Dec 2026): each week behind and this one, the time run drawn inside its bar,
    # its planned bar left pale around it — on the same scale, so a week run over its plan rises above it
    done = co.done_by_week(getattr(state, "runs", None) or [], co.own_rows(state.plan, state.rows))
    ran = {m: done.get(m, 0) for m in mondays if m <= m0 and m >= state.plan.start_monday}
    peak = max([planned.get(m, 0) for m in mondays] + list(ran.values()))
    tallest = next(m for m in mondays if max(planned.get(m, 0), ran.get(m, 0)) == peak)
    race_day = state.goal.race_day
    race_week = cp.monday_of(race_day) if race_day else None
    # the races on the way (an accepted one, or « Mes courses »): a flag over their week's bar
    met = {cp.monday_of(r.day): cp.race_name(r.structure) or "Course" for r in state.rows
           if r.kind != cp.RACE and cv.is_race(r.kind, r.structure) and r.status != co.CANCELLED}
    bars: list[dict] = []
    spans: list[dict] = []
    for m in mondays:
        key = "course" if m == race_week else _phase(m, state)
        cls = "race" if key == "course" else PHASE_CLASS.get(key, "none")
        minutes = planned.get(m, 0)
        word = "Course" if key == "course" else PHASE_WORD.get(key, "")
        label = hm(minutes) if minutes and (m == tallest or m == m0) else None
        did = ran.get(m)
        said = [cv.week_label(m), f"{hm_long(minutes)} prévues" if minutes else "rien de prévu"] + ([word] if word else [])
        if did is not None and m != race_week:
            said.insert(1, f"{hm_long(did)} faites" if did else "rien de fait")
        if m in met and m != race_week:
            said.append(f"course {met[m]}" if met[m] != "Course" else "une course")
        bars.append({"monday": m.isoformat(), "cls": cls, "flag": m in met and m != race_week, "h": 100 if m == race_week else
                     (round(12 + 88 * minutes / peak) if minutes else 4), "current": m == m0, "shown": m in shown,
                     "selected": m == selected,
                     # the time run (a week behind or this one): its own height on the same scale, 0 when nothing
                     "done": None if did is None or m == race_week else (round(12 + 88 * did / peak) if did else 0),
                     "short": did is not None and m < m0 and minutes > 0 and did < cp.SHORT_SHARE * minutes,
                     "hours": hm(did if did is not None and m < m0 else minutes) if minutes or did else "0",
                     "label": label, "aria": ("Cette semaine, " if m == m0 else "") + ", ".join(said),
                     # the bubble over a bar on hover (owner, 19 Dec 2026: where a tap leads, before the tap)
                     "tip": " · ".join([cv.week_label(m), *([word] if word else []),
                                        *([met[m]] if m in met and m != race_week else []),
                                        (f"{hm(did)} / {hm(minutes)}" if did is not None and m != race_week
                                         else hm(minutes)) if minutes else "rien de prévu"])})
        if not word and minutes:
            word = OUTSIDE_WORD  # a week of the plan's rows with no phase (before a restart): said too
        if word:
            if spans and spans[-1]["word"] == word:
                spans[-1]["last"] = m + timedelta(days=6)
            else:
                spans.append({"word": word, "cls": cls, "first": m, "last": m + timedelta(days=6)})
    if race_day is not None:
        for s in spans:
            if s["cls"] == "race":
                s["first"] = s["last"] = race_day
    legend: list[dict] = []
    for s in spans:  # one entry per phase (a phase back after another keeps its first span's start)
        same = next((x for x in legend if x["word"] == s["word"]), None)
        if same is None:
            legend.append(dict(s))
        else:
            same["last"] = s["last"]
    today = state.clock.today
    now = next((s for s in reversed(legend) if s["first"] <= today <= s["last"]), None)
    for s in legend:
        s["span"] = (f"{s['first'].day}{NBSP}{MOIS[s['first'].month - 1]}" if s["first"] == s["last"]
                     else span(s["first"], s["last"]))
    return {"bars": bars, "legend": [{"word": s["word"], "cls": s["cls"], "span": s["span"], "now": s is now} for s in legend],
            "aria": f"Le plan, {n} semaine{'s' if n > 1 else ''} : touche une semaine pour l’ouvrir"}


# ── the days ────────────────────────────────────────────────────────────────

class Ctx:
    """What every cell and the detail read once per page."""

    def __init__(self, state: co.State, *, coach: bool, critical, reference, laps: dict, moving=None,
                 names: dict | None = None, ai: bool = False, health: bool = False, readonly: bool = False,
                 ftp: float | None = None, watch: set[int] | None = None, weak: list[dict] | None = None):
        self.weak = [] if coach else weak or []  # the exercises of the last muscle test: health data, the athlete's own
        self.watch = watch or set()  # the sessions that propose to be sent to the watch (services/coros_watch.offered)
        self.state, self.coach, self.critical, self.reference, self.laps = state, coach, critical, reference, laps
        self.ftp = ftp  # the athlete's FTP: a ride's watts (docs/coaching.md › « Le vélo »)
        # a person the athlete showed the plan to in read-only (« Voir seulement », owner, 20 Dec 2026): every
        # session, never an action — no move, no edit, no comment, no session added
        self.readonly = coach and readonly
        # the athlete's own page, or a follower the athlete shows their heart rate and recovery to (owner, 8 Dec
        # 2026): the heart rate, the reasons, the recovery's lines, the run's readings — never an action of theirs
        self.health = coach and health
        self.sees = not coach or self.health
        # the plan adjusted by an AI exists for this athlete and this is their own page (services/plan_ai): a session
        # it changed says « ajustée »; on a follower's page only with the athlete's heart rate and recovery shown,
        # nothing at all while the feature is off
        self.ai = ai and self.sees
        self.names = names or {}
        self.today = state.clock.today
        self.live = [r for r in state.rows if r.status != co.CANCELLED]
        self.by_day: dict[date, list] = {}
        for r in self.live:
            self.by_day.setdefault(r.day, []).append(r)
        self.away: dict[date, list] = {}  # the sessions sent elsewhere from that day (its plan's day)
        for r in self.live:
            if r.status == co.PLANNED and r.auto_day is not None and r.auto_day != r.day and r.kind != cp.RACE \
                    and not r.pinned and r.origin == "auto":
                self.away.setdefault(r.auto_day, []).append(r)
        self.extras: dict[date, list] = {}
        for run in co.hors_plan(state.runs, state.rows):
            self.extras.setdefault(run.day, []).append(run)
        self.runs = {run.id: run for run in (*state.runs, *getattr(state, "others", ()))}
        self.off = co.off_days(state.plan)
        self.paused = co.pause_days(state.plan)
        self.agenda_away = state.agenda.away if state.agenda is not None else frozenset()
        self.first, self.last = cv.bounds(state)
        self.plan_from = min([state.plan.start_monday] + [r.day for r in self.live])
        self.plan_to = max([self.first] + [r.day for r in self.live]) if self.live else self.first
        self.moving = moving
        self.hard = cv.hard_days(self.live, moving) if moving is not None else frozenset()
        self.free = frozenset(self.extras)
        self.strength = strength.of_state(state)  # {day: strength.Day}, beside the runs (docs/coaching.md)
        self.waiting = set() if coach else {r.id for r in co.awaiting_debrief(self.live, self.today)}


def activity_href(run, ctx: Ctx) -> str | None:
    """The one page of a run (owner, 23 Dec 2026: « On ne peut pas tout avoir sur la même page »): its activity's,
    which holds its session too (`activity_card`). The athlete's own; a follower opens no activity."""
    return None if ctx.coach or run is None else f"/activity/{run.id}"


def _run_dur(run) -> int:
    return int(round(run.minutes))


def _session_item(r, ctx: Ctx, *, full: bool, shown: list[date]) -> dict:
    """A session in its cell: its kind in a word, its duration, its mini-graph; once done, what was run (and the
    planned time beside it when they differ); missed: no word, the cell struck through."""
    run = ctx.runs.get(r.activity_id) if r.activity_id else None
    name = session_name(r)
    key = (r.structure or {}).get("key")
    word = WORD_BY_KEY.get(str(key)) or (name if len(name) <= 12 else cv.short_title(r.kind, r.structure))
    status = r.status
    race = cv.is_race(r.kind, r.structure)
    item = {"type": "session", "id": r.id, "cls": "race" if race else cv.KIND_CLASS.get(r.kind, "easy"),
            "status": status, "word": word, "name": name, "race": race, "graph": None, "dur": "", "planned": None,
            "note": None}
    if status == co.DONE:
        did = run.minutes if run is not None else (r.done_minutes or r.minutes)
        item["dur"] = short(did)
        if abs(did - r.minutes) > max(SAME * r.minutes, 2) and r.kind != cp.RACE:
            item["planned"] = f"prévu {short(r.minutes)}"
        # planned against done at a glance: a gauge of the time run against the time planned (a shortened session:
        # part of it), and a mark on a session a run replaced
        item["outcome"] = co.outcome(r, did)
        if item["outcome"] == co.RACCOURCIE:
            meant = co.planned_minutes(r)
            item["ratio"] = max(5, min(100, round(100 * did / meant)))
            item["planned"] = f"prévu {short(meant)}"
        laps = ctx.laps.get(run.id) if run is not None else None
        item["graph"] = run_graph(run, laps) if run is not None else block_graph()
        item["href"] = activity_href(run, ctx)
        item["note"] = "fait"
        # asked on the session itself, on a phone (owner, 25 Dec 2026: « On a encore les données du jour en doublon »:
        # a card under the calendar said the session again to ask it); today's and yesterday's only
        item["ask"] = not ctx.coach and r.ressenti is None and (ctx.today - r.day).days <= 1
        if item["ask"] and item["href"]:
            item["href"] += "#ressenti"
    else:
        item["dur"] = "" if r.kind == cp.RACE else short(r.minutes)
        item["graph"] = None if r.kind == cp.RACE else planned_graph(r.structure)
        if status == co.MISSED:
            item["outcome"] = co.MANQUEE
            # no word in the cell (owner, 10 Dec 2026: « Plutôt que d'écrire pas faite, en gris ou barré non ?
            # Trouve un moyen visuel »): the cell is greyed, dashed, its name struck through (.is-missed); a screen
            # reader hears « pas faite » in the day's label
            item["note"] = None
        # an AI adjustment is never said in the cell (owner, 17 Dec 2026: « Met pas que c'est ajusté en fait on s'en
        # fiche de cette information »): the session shows what it is now, nothing more
    if r.kind == cp.RACE:
        t = cv.goal_time(ctx.state.goal, ctx.coach)
        item["dur"] = t["label"] if t and status != co.DONE else item["dur"]
    if full and status in (co.PLANNED, co.MISSED):  # the week view's card: the targets visible without opening
        item["lines"] = plan_lines(r, critical=ctx.critical, ftp=ctx.ftp, reference=ctx.reference if ctx.sees else None,
                                   goal=ctx.state.goal)
    if ctx.moving is None and not ctx.readonly and co.movable(r, ctx.today):
        hand = cv.drops(r, shown, ctx.live, ctx.today, ctx.free)
        item["hand"] = hand if hand["to"] else None
    return item


def adjusted(row) -> bool:
    """A session an AI adjustment changed (services/plan_ai marks its structure), still to do."""
    from app.services import plan_ai

    return row.status == co.PLANNED and plan_ai.ai_adjusted(row)


def _said(r, ctx: Ctx) -> str:
    """What a screen reader says of a session in its cell: « séance intense faite, 1 h 03, prévu 1 h 35 »."""
    name = cp.title(r.kind, r.structure)
    name = name if cp.is_held(r.structure) or cp.is_declared(r.structure) else name.lower()
    run = ctx.runs.get(r.activity_id) if r.activity_id else None
    if r.status == co.DONE:
        did = run.minutes if run is not None else (r.done_minutes or r.minutes)
        verdict = co.outcome(r, did)
        meant = co.planned_minutes(r)
        out = f"{name} {co.OUTCOME_WORD.get(verdict or co.FAITE, 'faite')}, {hm_long(did)}"
        if abs(did - meant) > max(SAME * meant, 2) and r.kind != cp.RACE:
            out += f", prévu {hm_long(meant)}"
        was = co.replaced_title(r) if verdict == co.REMPLACEE else None
        if was:
            out += f", à la place de : {was.lower()}"
        return out
    if r.kind == cp.RACE:
        return name
    word = "pas faite" if r.status == co.MISSED else "prévue"
    return f"{name} {word}, {hm_long(r.minutes)}"


STRENGTH = "Renforcement"
STRENGTH_SAID = {strength.PLANNED: "prévu", strength.DONE: "fait", strength.OPEN: "pas fait"}


def strength_detail(day: date, ctx: Ctx) -> dict | None:
    """The day's strength session: its exercises while it is to do, « C’est fait » and « Pas ce jour-là » (the
    athlete's own; one a watch recorded has nothing to untick)."""
    gym = ctx.strength.get(day)
    if gym is None:
        return None
    done = gym.status == strength.DONE
    bike = co.plan_sport(ctx.state.plan) == cp.BIKE
    acts = []
    if not ctx.coach:
        if done:
            acts = [] if gym.recorded else [("undo", "Pas faite")]
        elif day <= ctx.today:
            acts = [("done", "C’est fait")]
        if gym.status == strength.PLANNED:
            acts.append(("skip", "Un autre jour"))
    return {"id": f"r{day.isoformat()}", "iso": day.isoformat(), "title": STRENGTH, "status": gym.status,
            "status_line": {strength.DONE: "fait", strength.OPEN: "pas fait"}.get(gym.status, ""),
            "dur": hm(gym.minutes), "acts": acts, "can_stop": not ctx.coach and not done,
            "load": strength.load_line(gym.stage), "care": strength.CARE,
            "progress": None if done else strength.progress(gym.stage),
            # where it is done, the athlete's one choice (owner, 26 Dec 2026): at home or in a gym
            "place": None if ctx.coach or done else "gym" if strength.in_gym(ctx.state.plan) else "home",
            "exercises": [] if done else strength.session(
                gym.light, bike, ctx.weak, stage=gym.stage, gym=strength.in_gym(ctx.state.plan),
                downhill=not bike and ctx.state.inputs.goal.race_day is not None and ctx.state.inputs.goal.trail)}


def cell(day: date, ctx: Ctx, selected: date, *, full: bool, shown: list[date], month: date | None = None) -> dict:
    """One day: its sessions (planned, done, missed), the runs outside the plan, the sessions sent elsewhere from
    it (« → jeudi »), unavailable (« Indispo »: the athlete's, or — the athlete's page only — an away day of their
    agenda), and what a screen reader says of it all."""
    today = ctx.today
    rows = ctx.by_day.get(day, [])
    items = [_session_item(r, ctx, full=full, shown=shown) for r in rows]
    # the session that takes the day left when another is put here (services/coaching.move): shown before the drop
    trade = next((r.id for r in rows if r is not ctx.moving and r.status == co.PLANNED and r.kind != cp.RACE
                  and not cp.is_event(r.structure)), None)
    for item in items:
        item["trade"] = item["id"] == trade
        item["held"] = ctx.moving is not None and item["id"] == ctx.moving.id
    said = [_said(r, ctx) for r in rows]
    for run in ctx.extras.get(day, []):
        laps = ctx.laps.get(run.id)
        items.append({"type": "run", "id": run.id, "cls": "extra", "status": co.DONE, "word": EXTRA_WORD,
                      "dur": short(run.minutes), "graph": run_graph(run, laps), "note": None,
                      "href": activity_href(run, ctx),
                      "planned": None, "race": False,
                      "drag": day.isoformat() if not ctx.coach and ctx.moving is None else None})
        said.append(f"sortie hors plan, {hm_long(run.minutes)}")
    paused = day in ctx.paused  # a follower sees it too: there is no reason to tell (coaching.set_pause)
    gym = ctx.strength.get(day)
    if gym is not None:
        items.append({"type": "strength", "id": day.isoformat(), "cls": "strength", "status": gym.status,
                      "word": "Renfo", "name": STRENGTH, "dur": short(gym.minutes), "graph": None, "note": None,
                      "planned": None, "race": False})
        said.append(f"renforcement {STRENGTH_SAID[gym.status]}, {hm_long(gym.minutes)}")
    off = not ctx.coach and not paused and (day in ctx.off or day in ctx.agenda_away)  # never why to a follower
    went = []
    for r in ctx.away.get(day, []):
        to = r.day
        went.append({"word": cv.short_title(r.kind, r.structure), "to": f"{JOURS[to.weekday()]} {to.day}",
                     "iso": to.isoformat()})
        said.append(f"{cp.title(r.kind, r.structure).lower()} déplacée au {day_long(to)}")
    stuck = off and any(r.status == co.PLANNED and r.kind != cp.RACE for r in rows)  # no other day took it
    if off:
        said.insert(0, "indisponible" + (", séance à déplacer" if stuck else ""))
    if paused:
        said.insert(0, "pause")
    in_plan = ctx.plan_from <= day <= max(ctx.plan_to, ctx.plan_from)
    out = {"iso": day.isoformat(), "num": day.day, "wd": JOURS[day.weekday()], "wd_long": JOURS_L[day.weekday()],
           "month": MOIS[day.month - 1], "today": day == today, "past": day < today, "selected": day == selected,
           "outside": month is not None and day.month != month.month, "in_plan": in_plan, "off": off,
           "paused": paused,
           "stuck": stuck,
           "entries": items, "went": went, "monday": cp.monday_of(day).isoformat(),
           "aria": day_long(day) + (" (aujourd’hui)" if day == today else "") + ", "
           + (" ; ".join(said) if said else (REST_WORD.lower() if in_plan else "hors du plan")),
           "rest": not items and not went and in_plan and not off and not paused}
    if ctx.moving is not None:
        out["target"], out["warn"] = cv.drop(day, ctx.moving, today, ctx.free, ctx.hard)
        out["source"] = day == ctx.moving.day
        out["trades"] = trade is not None and ctx.moving.day >= today  # a day gone by is not given in exchange
    return out




def week_head(monday: date, ctx: Ctx, done: dict) -> dict:
    """A week's line: « Base · 3h59 faites · 8h15 prévues » with its progress."""
    state = ctx.state
    summary = cv.week_summary(state, monday, done)
    note = cv.week_note(state, monday, not ctx.sees)
    planned, did = summary["planned"], summary["done"]
    future = monday > cp.monday_of(ctx.today)
    line = (f"{hm(planned)} prévues" if future else f"{hm(did)} faites · {hm(planned)} prévues") if planned else (
        f"{hm(did)} faites" if did else "")
    aria = summary["aria"]
    # no sentence about an automatic change on the week (owner, 9 Dec 2026: « Semaine allégée, c'est aussi le genre
    # de texte dont on se fout »): what changed and why is on the session's own day; the week keeps its numbers.
    # Nor that two hard days follow each other (owner, 24 Dec 2026: « Retire le message »)
    return {"monday": monday.isoformat(), "phase": note["phase"], "line": line, "aria": aria,
            "phase_cls": PHASE_CLASS.get(_phase(monday, state), "none"),
            "fill": summary["fill"], "future": future,
            "current": monday == cp.monday_of(ctx.today)}


# ── the day's detail ────────────────────────────────────────────────────────

def _card_for(state: co.State, run) -> "runs_.Card | None":
    """The plan's own reading of a run (coaching_runs), kept on the session that holds it, whatever its notice."""
    holder = runs_.holder_of(state, run.id)
    a = runs_.answer_of(holder) if holder is not None else None
    if a is None:
        return None
    row = next((x for x in state.rows if x.id == a.get("row")), None) if a.get("row") else None
    return runs_.Card(run, a.get("case") or runs_.FREE, row, holder, a)


def reading(state: co.State, card: "runs_.Card") -> list[str]:
    """What a run that was not the session planned moved in the plan, in one plain sentence: « Ton fartlek passe à
    vendredi. ». What it was counted as is the session's own title (« Séance intense », in place of the footing):
    never said again (owner, 23 Dec 2026: « C’est encore brouillon tout ça »)."""
    a = card.answer or {}
    what = str(a.get("what") or runs_.EASY)
    out: list[str] = []
    report = a.get("report") or {}
    case = a.get("case") or card.case
    planned = (a.get("was") or (runs_.snapshot(card.row) if card.row is not None else None)) \
        if case in (runs_.MISFIT, runs_.MISSED, runs_.BRISK) else None
    if what == runs_.EASY and planned and report.get("state") in (runs_.YES, runs_.NONE):
        mine, goes, _them = cv._your_session(planned)
        if report.get("state") == runs_.YES:
            out.append(cv._sentence(f"{mine} {goes.split()[1]} à {cv._wd(report['to'])}."))
        else:
            out.append(cv._sentence(f"aucun autre jour ne peut accueillir {mine} cette semaine."))
    return out


def compare(did: float, planned: float) -> str:
    """The comparison in one plain sentence: « 19 min de moins que prévu. », « Durée prévue tenue. »."""
    gap = did - planned
    if abs(gap) <= max(SAME * planned, 2):
        return "Durée prévue tenue."
    return f"{hm(abs(gap))} de {'moins' if gap < 0 else 'plus'} que prévu."


def _done_block(run, ctx: Ctx, row=None) -> dict:
    """« Fait »: the real run, said and drawn as on its own page (services/session_result) — its figures (the heart rate
    on the athlete's page, and a follower's the athlete shows it to) and its chart, no heart rate in it for another
    follower. `line`: the same in short, for a card that opens it; `rest`: without the time, said beside it."""
    climb = cv.climb_of(row) if row is not None else None
    speed = run.speed or (run.km * 1000 / (run.minutes * 60) if run.km and run.minutes else None)
    facts = session_result.facts(
        run.sport, distance=run.km * 1000, seconds=run.minutes * 60, speed=speed, dplus=run.dplus,
        dplus_aim=viz.dplus(climb) if climb else None, hr=run.hr if ctx.sees else None,
        hr_max=run.hr_peak if ctx.sees else None)
    laps = ctx.laps.get(run.id)
    if not ctx.sees and isinstance(laps, list):
        laps = [{k: v for k, v in lap.items() if k != "average_heartrate"} for lap in laps if isinstance(lap, dict)]
    chart = session_result.chart(laps, run.sport, pieces=len(getattr(run, "pieces", ()) or (run.id,)),
                                 distance=run.km * 1000, seconds=run.minutes * 60)
    if chart is not None and chart["figure"] is not None:  # no table here
        chart["figure"]["data"] = chart["figure"]["data"].replace('"rows":"#laps-rows"', '"rows":null')
    return {"id": run.id, "name": run.name or "Sortie", "facts": facts, "chart": chart,
            "line": session_result.brief(facts), "rest": session_result.brief(facts, said=True),
            "href": activity_href(run, ctx)}


def edit_form(r, critical, bike: bool) -> dict:
    """« Modifier » › « Simple »: the session's intensity and pace, and what may be chosen — {level, levels: [(n, word,
    offered)], allowed: {kind: its levels, its own first}, pace, paces: [(value, label)], climb}. The paces offered
    around the athlete's own (from « vite » to 2 min slower than easy), all of cp.PACE_RANGE without a critical speed."""
    allowed = {k: cp.levels_of(k, bike) for k in cp.EDITABLE}
    level = cp.main_level(r.kind, r.structure)
    lo, hi = cp.PACE_RANGE
    if critical is not None:
        lo = max(lo, int(pace.vo2max(critical)[0]) - 30)
        hi = min(hi, int(pace.easy_cap(critical)) + 120)
    lo, hi = lo - lo % cp.PACE_STEP, hi - hi % cp.PACE_STEP
    paces = [(str(s), f"{cv.pace_label(s)}{NNBSP}/km") for s in range(lo, hi + 1, cp.PACE_STEP)]
    aim = [int(x) for x in ((r.structure or {}).get("cible") or {}).get("pace") or ()]
    chosen = ""
    if len(aim) == 2:
        chosen = str(aim[0]) if aim[0] == aim[1] else f"{aim[0]}-{aim[1]}"
        if chosen not in {value for value, _ in paces}:
            paces.insert(0, (chosen, f"{cv.pace_range(*aim)}{NNBSP}/km"))
    return {"level": level, "allowed": allowed, "pace": chosen, "paces": [] if bike else paces,
            "climb": r.kind == cp.HILLS,
            "levels": [(n, word[:1].upper() + word[1:], n in allowed.get(r.kind, ()) or n == level)
                       for n, word in cp.LEVELS.items()]}


CARRY_FROM = 90  # (H) minutes: from here a session says what to eat (Jeukendrup 2014 starts at 1 h, for a race's effort)


def carry(row) -> str | None:
    """What to eat on a session of 1h30 or more: the grams of carbohydrate an hour its duration calls for, the bands
    of the race page (race_prep.FUEL, Jeukendrup 2014). « Jusqu'à »: an easy run burns less than a race."""
    if row.kind == cp.RACE or row.status != co.PLANNED or row.minutes < CARRY_FROM:
        return None
    grams = [g for start, g in rp.FUEL if row.minutes * 60 >= start][-1]
    return rp.fr(f"À emporter : jusqu’à {grams} g de glucides par heure.")


def fuel(row) -> dict | None:
    """`carry` drawn, a tile beside the pace and the heart rate (coaching_picture's gauges): one sachet per 30 g."""
    grams = [g or 0 for start, g in rp.FUEL if row.minutes * 60 >= start][-1:] if carry(row) else []
    if not grams:
        return None
    return {"label": "Glucides max", "value": str(grams[0]), "unit": f"{NNBSP}g", "gels": grams[0] // 30, "word": "par heure"}


def drawn(sessions: list[tuple[str, int, dict | None]]) -> list[dict]:
    """Sessions side by side on one scale, the longest across the whole width: [{graph, cls, w, dur, name}] of
    (kind, minutes, structure)."""
    longest = max((m for _, m, _ in sessions), default=0) or 1
    return [{"graph": planned_graph(s) or block_graph(), "cls": cv.KIND_CLASS.get(k, "easy"), "dur": hm(m),
             "w": max(round(100 * m / longest), 8), "name": cp.title(k, s)} for k, m, s in sessions]


def around(bars: list[dict]) -> list[dict]:
    """The strip's weeks around this one (four behind, two ahead), each with its hours: run when it is behind, planned
    otherwise. « Discuter de mon plan » draws them under an answer on the load."""
    now = next((i for i, b in enumerate(bars) if b["current"]), None)
    if now is None:
        return []
    kept = bars[max(now - 4, 0):now + 3]
    top = max([max(b["h"], b["done"] or 0) for b in kept if b["cls"] != "race"] or [100])
    return [{**b, "h": min(round(100 * b["h"] / top), 100),
             "done": None if b["done"] is None else min(round(100 * b["done"] / top), 100)} for b in kept]


def quick_options(row) -> list[dict]:
    """The one-tap changes of a session still to do, each with what it gives: « Plus court · 40 min »."""
    out = []
    for value, (kind, minutes, structure) in cp.alternates(row.kind, row.minutes, row.structure).items():
        reps = next((f"{s['reps']} × {s['effort']} min" for s in structure.get("steps") or [] if s.get("t") == "bloc"),
                    None)
        gives = [hm(minutes)] + ([reps] if reps else []) if value == cp.COURT else [
            cp.title(kind, structure), hm(minutes)]
        now, was = drawn([(kind, minutes, structure), (row.kind, row.minutes, row.structure)])
        out.append({"value": value, "label": "Plus court" if value == cp.COURT else "Plus facile",
                    "shape": now, "was": was,
                    "gives": rp.fr(" · ".join(gives))})
    if co.restorable(row):
        out.append({"value": cp.ORIGINE, "label": "Séance d’origine", "gives": "Celle du plan"})
    return out


def _plain_plan(title: str, dur: str | None) -> dict:
    """« Prévu » of a session a run took the place of: its name and its duration, no target."""
    return {"lines": [{"what": title, "dur": dur, "targets": []}], "total": dur, "distance": None, "feel": None,
            "fixed": True}


def _detail_session(r, ctx: Ctx, base: str) -> dict:
    state, coach, today = ctx.state, ctx.coach, ctx.today
    run = ctx.runs.get(r.activity_id) if r.activity_id else None
    info = cv._session(r, state, ctx.reference if ctx.sees else None, ctx.runs, coach, ctx.names, ctx.critical, ftp=ctx.ftp,
                       health=ctx.health)
    title = session_name(r)
    planned = plan_lines(r, critical=ctx.critical, ftp=ctx.ftp, reference=ctx.reference if ctx.sees else None,
                         goal=state.goal)
    picture = coaching_picture.of(r, planned, critical=ctx.critical, reference=ctx.reference if ctx.sees else None)
    done: dict | None = None
    status_line = None
    was: dict[str, str | None] | None = None
    if r.status == co.DONE:
        # a run that took the place of the session planned, or came on a day with none: « Prévu » is the session of
        # before, never the run's own duration
        meant_was = ((r.structure or {}).get("answer") or {}).get("was")
        if isinstance(meant_was, dict) and meant_was.get("kind"):
            if meant_was["kind"] != r.kind or cp.is_declared(r.structure):
                name, length = cv.name_of(meant_was["kind"], meant_was.get("structure")), hm(co.planned_minutes(r))
                was = {"title": name, "dur": length}
                planned, picture = _plain_plan(name, length), None
            elif co.planned_minutes(r) != r.minutes:  # the same kind, its minutes set to the run's
                planned, picture = _plain_plan(title, hm(co.planned_minutes(r))), None
        elif cp.is_declared(r.structure) or ((r.structure or {}).get("answer") or {}).get("created"):
            was = {"title": NOTHING_PLANNED, "dur": None}
            planned, picture = _plain_plan(NOTHING_PLANNED, None), None
        did = run.minutes if run is not None else (r.done_minutes or r.minutes)
        verdict = co.outcome(r, did)
        instead = co.replaced_title(r) if verdict == co.REMPLACEE else None
        if instead:  # the session a run took the place of, by its name
            status_line = f"Remplacée · {hm(did)} (prévu : {instead[:1].lower()}{instead[1:]})"
        elif verdict == co.RACCOURCIE:
            meant = co.planned_minutes(r)
            status_line = f"Raccourcie · {hm(did)} sur {hm(meant)} prévues ({round(100 * did / meant)}{NBSP}%)"
        else:
            status_line = f"Fait · {hm(did)}" + (f" (prévu {hm(r.minutes)})" if r.kind != cp.RACE and
                                                   abs(did - r.minutes) > max(SAME * r.minutes, 2) else "")
        done = {"run": None, "manual": run is None,
                "compare": compare(did, co.planned_minutes(r)) if r.kind != cp.RACE and was is None else None}
    elif r.status == co.MISSED:
        status_line = "Pas faite"
    elif r.day < today:
        status_line = "Prévue, pas encore cochée"
    # what the plan changed by itself because of this run, and the reading's corrections (the athlete's own)
    changed, fixes = [], []
    if run is not None:
        card = _card_for(state, run)
        if card is not None:
            rc = cv.run_card(state, card)
            if ctx.sees:
                changed += reading(state, card)
            if rc["said"]:
                changed.append(rc["said"])
            # the athlete's own: a weekly session the plan set by itself, taken back. Neither « Ce n’est pas cette
            # séance » nor « Corriger : c’était une sortie tranquille » since 23 Dec 2026 (owner: « je ne comprends pas
            # à quoi ça sert », « on met déjà le ressenti »)
            if rc["back"] and not coach:
                fixes.append({"action": "pas-chaque-semaine", "label": rc["back"], "run": run.id})
    if info["why"] and info["why"] not in changed:
        changed.append(info["why"])
    if info["change"] and info["change"]["text"] not in changed and not info["why"] and not info["form"]:
        changed.append(info["change"]["text"])
    came = None
    if (not coach and r.auto_day is not None and r.auto_day != r.day and r.status == co.PLANNED
            and r.auto_day in ctx.off):
        came = f"Déplacée de {JOURS_L[r.auto_day.weekday()]} {r.auto_day.day}."
    actions = []
    if not ctx.moving and not ctx.readonly:
        if info["can_done"]:
            actions.append({"kind": "status", "value": "done", "label": "C’est fait", "main": r.status == co.PLANNED})
        if info["can_missed"]:
            actions.append({"kind": "status", "value": "missed", "label": "Pas faite"})
        if info["can_move"]:
            actions.append({"kind": "move", "label": info["move_word"]})
        # a weekly session: « Modifier » opens, in place, its day, its duration, its name and « Retirer » (opened from
        # the session itself, owner, 8 Dec 2026; the only place it is set since 23 Dec 2026, no row in Réglages)
        if r.status == co.PLANNED and r.day >= today and cp.is_weekly(r.structure):
            actions.append({"kind": "fixed", "label": "Modifier"})
        elif info["can_edit"]:
            actions.append({"kind": "edit", "label": "Modifier",
                            "build": None if r.kind == cp.RACE else {
                                **cp.custom_form(r.structure), "sport": co.row_sport(r, ctx.state.plan)},
                            "built": cp.is_custom(r.structure),
                            "quick": quick_options(r) if r.status == co.PLANNED else [],
                            "form": edit_form(r, ctx.critical, cp.is_bike(r.structure))})
        if not coach and r.status == co.PLANNED and r.day >= today and cp.is_club(r.structure):
            actions.append({"kind": "club", "label": "Retirer"})
        if info["undo"]:
            actions.append({"kind": "status", "value": "reset", "label": info["undo"]})
        if coach or r.status == co.DONE:
            own = r.coach_comment if coach else r.note
            actions.append({"kind": "note", "label": ("Commenter" if coach else
                                                      ("Modifier ma note" if own else "Ajouter une note"))})
    aim = info["target"] or {}
    # the short card that opens it, the same in the day's detail and in « + »'s panel: what became of it, its figures
    block = _done_block(run, ctx, r) if run is not None and done else None
    if block is not None:
        done, line = {**(done or {}), "run": block}, block["rest"]
    else:
        line = [] if done else [x for x in (planned["total"], planned.get("distance")) if x]
    ask = not coach and r.status == co.DONE and r.ressenti is None
    weekly = f"Chaque {JOURS_L[co.weekly_day(r)]}" if cp.is_weekly(r.structure) else None
    return {"id": r.id, "title": title, "weekly": weekly,
            "cls": "race" if cv.is_race(r.kind, r.structure) else cv.KIND_CLASS.get(r.kind, "easy"), "status": r.status,
            "around": info["around"] if r.status == co.PLANNED else None,
            "hr_missing": aim.get("missing"), "hr_href": aim.get("href"),
            "kind": r.kind, "minutes": r.minutes, "planned": planned, "picture": picture,
            "status_line": status_line, "line": line, "ask": ask, "done": done, "was": was, "href": activity_href(run, ctx),
            "changed": changed, "fixes": fixes, "came": came, "slot": info["slot"], "can_slot": info["can_slot"],
            "suggest": info["suggest"], "form": info["form"], "race_href": info["race_href"],
            "note": r.note, "coach_comment": r.coach_comment, "comment_by": info["comment_by"],
            "ressenti": r.ressenti, "rate": not coach and r.status == co.DONE, "actions": actions,
            "done_manual": info["done_manual"], "done_min": r.done_minutes, "text": info["text"],
            "can_tick": info["can_tick"], "carry": carry(r), "fuel": fuel(r), "ai": ctx.ai and adjusted(r),
            "watch": r.id in ctx.watch}


def activity_card(state: co.State, activity_id: int, *, critical=None, hr_reference: float | None = None,
                  ftp: float | None = None, names: dict | None = None) -> dict | None:
    """A run's session, on its activity's page: the one page of a session done (owner, 23 Dec 2026: « On ne peut pas
    tout avoir sur la même page et uniformiser ? »), opened from Coaching, Activités or Santé. The athlete's own.
    {run, day, title, cls, plan, …} of the session that holds it, or of a run outside the plan (`extra`); `pieces`:
    the other activities of the same outing (coaching.outings). None when Coaching has nothing to say of it."""
    run = next((x for x in (*state.runs, *getattr(state, "others", ()))
                if activity_id in (getattr(x, "pieces", ()) or (x.id,))), None)
    if run is None:
        return None
    ctx = Ctx(state, coach=False, critical=critical, reference=hr_reference, laps={}, names=names, ftp=ftp)
    pieces = getattr(run, "pieces", ()) or ()
    out = {"run": run.id, "day": run.day.isoformat(), "extra": False,
           "outing": {"n": len(pieces), "dur": hm(run.minutes),
                      "others": [i for i in pieces if i != activity_id]} if len(pieces) > 1 else None}
    row = next((r for r in ctx.live if r.activity_id == run.id and r.status == co.DONE), None)
    if row is not None:
        s = _detail_session(row, ctx, "/coaching")
        climb = cv.climb_of(row) if s["was"] is None else None
        lines = s["planned"]["lines"]
        one = lines[0] if len(lines) == 1 else None
        if s["was"]:
            plan = [f"{s['was']['title']} {s['was']['dur']}" if s["was"]["dur"] else s["was"]["title"]]
        elif row.kind == cp.RACE:
            plan = []
        elif s["planned"].get("fixed"):
            plan = [s["planned"]["total"]]
        else:
            plan = [x for x in (s["planned"]["total"], s["planned"]["distance"],
                                *(one["targets"] if one else [])) if x]
        if climb:
            plan.append(f"{viz.dplus(climb)} visés")
        return {**out, "session": s, "title": s["title"], "cls": s["cls"], "plan": plan,
                "lines": lines if one is None else [], "compare": (s["done"] or {}).get("compare"),
                "changed": s["changed"], "attach": None}
    if run not in ctx.extras.get(run.day, []) or not ctx.plan_from <= run.day:
        return None
    card = _card_for(state, run)
    said = []
    if card is not None:
        rc = cv.run_card(state, card)
        said = reading(state, card) + ([rc["said"]] if rc["said"] else [])
    return {**out, "extra": True, "session": None, "title": EXTRA_TITLE, "cls": "extra", "plan": [], "lines": [],
            "compare": None, "changed": said, "attach": cv._attach(run, ctx.live, ctx.today)}


PAUSE_LENGTHS = ((3, "3 jours"), (7, "1 semaine"), (14, "2 semaines"))  # choix pratique: the lengths one tap sets


def pause_choices(day: date, ctx: Ctx) -> dict | None:
    """« Faire une pause » from this day (today when the day is behind): the lengths offered, and the bounds of « Je
    reprends le… ». The athlete's own; None once a pause runs or is set (its line above the calendar changes it)."""
    if ctx.coach or co.pause_at(ctx.state.plan, ctx.today) is not None:
        return None
    first = max(day, ctx.today)
    return {"day": first.isoformat(), "lengths": PAUSE_LENGTHS, "min": (first + timedelta(days=1)).isoformat(),
            "max": (first + timedelta(days=cp.PAUSE_MAX)).isoformat()}


def pause_line(ctx: Ctx) -> dict | None:
    """The pause running, or the next one: « En pause. Reprise lundi 4 janvier », its days one by one
    (n, gone) and whether the return is gentle (easy)."""
    span_ = co.pause_at(ctx.state.plan, ctx.today)
    if span_ is None:
        return None
    first, last = span_
    back = last + timedelta(days=1)
    running = first <= ctx.today
    return {"running": running, "own": not ctx.coach, "easy": cp.eases_back(first, last),
            "n": (last - first).days + 1, "gone": max((ctx.today - first).days, 0),
            "title": "En pause" if running else f"Pause dès {day_long(first)}",
            "text": f"Reprise {day_long(back)}", "back": back.isoformat(),
            "min": (max(first, ctx.today) + timedelta(days=1)).isoformat(),
            "max": (first + timedelta(days=cp.PAUSE_MAX)).isoformat()}


def detail(day: date, ctx: Ctx, base: str) -> dict:
    """The day chosen: its sessions (« Prévu », « Fait », « Ressenti », the actions), the runs outside the plan
    (« Fait », and « C’est ma séance de … » when one may have been the week's), the sessions sent elsewhere from it,
    and whether the athlete is available that day (the toggle: a day after today, the athlete's own)."""
    state, today = ctx.state, ctx.today
    sessions = [_detail_session(r, ctx, base) for r in ctx.by_day.get(day, [])]
    extras = []
    for run in ctx.extras.get(day, []):
        block = _done_block(run, ctx)
        attach = None if ctx.coach else cv._attach(run, ctx.live, today)
        card = _card_for(state, run)
        said = []
        if card is not None and ctx.sees:
            rc = cv.run_card(state, card)
            said = reading(state, card) + ([rc["said"]] if rc["said"] else [])
        extras.append({**block, "attach": attach, "changed": said})
    went = [{"title": cp.title(r.kind, r.structure), "to": day_long(r.day), "iso": r.day.isoformat(),
             "dur": hm(r.minutes)} for r in ctx.away.get(day, [])]
    off = not ctx.coach and day in ctx.off and day not in ctx.paused
    away = not ctx.coach and day in ctx.agenda_away and not off
    coming = None
    if not sessions and day >= today:
        nxt = next((r for r in ctx.live if r.day > day and r.status == co.PLANNED), None)
        if nxt is not None:
            coming = {"iso": nxt.day.isoformat(), "what": f"{cp.title(nxt.kind, nxt.structure)}"
                      + ("" if nxt.kind == cp.RACE else f" {hm(nxt.minutes)}"), "when": day_long(nxt.day)}
    rate = next((s for s in sessions if s["rate"]), None)
    return {"iso": day.isoformat(), "title": day_title(day, today), "sessions": sessions, "extras": extras,
            "strength": strength_detail(day, ctx), "strength_off": not ctx.coach and strength.is_off(state.plan),
            "went": went, "off": off, "away": away, "coming": coming, "paused": day in ctx.paused,
            "can_off": not ctx.coach and day > today and day <= ctx.last + timedelta(days=6)
            and day not in ctx.paused,
            "pause": pause_choices(day, ctx),
            "rate_id": rate["id"] if rate else None,
            "rest": not sessions and not extras and not went,
            # « Ajouter une séance »: a kind and a duration, or built block by block; « Chaque semaine » ticked, a weekly one
            "can_add": not ctx.readonly and day >= today, "weekday": JOURS_L[day.weekday()],
            "build_new": cp.custom_form(None)}


# ── the page ────────────────────────────────────────────────────────────────

def anchors(state: co.State, d: date | None, w: date | None, m: date | None) -> tuple[date, date, date]:
    """(the day chosen, the Monday of the week shown, the first of the month shown).
    - The day: the one asked (`jour`, `d`), held to the calendar's bounds; else today when it is in the week or the
      month asked (or nothing is asked); else that week's or month's first session, else its first day.
    - The week: the one asked (`w`), else the day's. The month: the one asked (`m`), else the week's when only a
      week was asked (its Thursday's month), else the day's."""
    today = state.clock.today
    first, last = cv.bounds(state)
    lo, hi = first, last + timedelta(days=6)
    live = sorted(r.day for r in state.rows if r.status != co.CANCELLED)
    if d is not None:
        d = min(max(d, lo), hi)
    if w is not None:
        w = min(max(cp.monday_of(w), first), last)
    if m is not None:
        m = min(max(first_of(m), first_of(lo)), first_of(hi))
    if d is None:
        if w is not None:
            days = [w + timedelta(days=i) for i in range(7)]
        elif m is not None:
            days = [x for x in month_days(m) if x.month == m.month]
        else:
            days = [today]
        if today in days:
            d = today
        else:
            inside = [x for x in live if days[0] <= x <= days[-1]]
            d = inside[0] if inside else days[0]
    week = w if w is not None else cp.monday_of(d)
    if m is None:
        m = first_of(week + timedelta(days=3)) if w is not None else first_of(d)
    return d, week, m


def page(state: co.State, *, d: date | None = None, w: date | None = None, m: date | None = None,
         vue: str | None = None, move: int | None = None, coach: bool = False, health: bool = False,
         hr_reference: float | None = None,
         critical=None, names: dict | None = None, laps: dict | None = None, base: str = "/coaching",
         ai: bool = False, adjustments: list | None = None, readonly: bool = False, ftp: float | None = None,
         watch: set[int] | None = None, weak: list[dict] | None = None) -> dict:
    """Everything the swapped part draws (see the module's docstring). `laps`: {activity id: laps} of the runs of
    the days shown (one query, coaching_screen.run_ids: no stream is read). `health`: a follower the athlete shows
    their heart rate and recovery to (routers/coaching.Scope.health). `readonly`: a follower who may only look
    (routers/coaching.Scope.edit false): no action, nothing to move."""
    today = state.clock.today
    selected, monday, month = anchors(state, d, w, m)
    live = [r for r in state.rows if r.status != co.CANCELLED]
    moving = next((r for r in live if r.id == move and co.movable(r, today)), None) if move and not (
        coach and readonly) else None
    ctx = Ctx(state, coach=coach, critical=critical, reference=hr_reference, laps=laps or {}, moving=moving,
              names=names, ai=ai, health=health, readonly=readonly, ftp=ftp, watch=watch, weak=weak)
    done = co.done_by_week(getattr(state, "runs", None) or [], co.own_rows(state.plan, state.rows))
    week_days = [monday + timedelta(days=i) for i in range(7)]
    week_cells: list[dict] = []
    mdays = month_days(month)
    shown_days = sorted(set(week_days) | set(mdays))
    week = {"monday": monday.isoformat(), "title": week_title(monday), "head": week_head(monday, ctx, done),
            "prev": (monday - timedelta(weeks=1)).isoformat() if monday > ctx.first else None,
            "next": (monday + timedelta(weeks=1)).isoformat() if monday < ctx.last else None,
            "days": week_cells,
            "has_today": monday <= today < monday + timedelta(days=7)}
    rows = []
    for i in range(0, len(mdays), 7):
        mon = mdays[i]
        rows.append({"head": week_head(mon, ctx, done), "monday": mon.isoformat(),
                     "days": [cell(x, ctx, selected, full=False, shown=shown_days, month=month)
                              for x in mdays[i:i + 7]]})
    week_cells += [cell(x, ctx, selected, full=True, shown=shown_days) for x in week_days]
    lo_m, hi_m = first_of(ctx.first), first_of(ctx.last + timedelta(days=6))
    mon_view = {"first": month.isoformat()[:7], "title": month_title(month), "rows": rows,
                "prev": add_months(month, -1).isoformat()[:7] if month > lo_m else None,
                "next": add_months(month, 1).isoformat()[:7] if month < hi_m else None,
                "has_today": month.year == today.year and month.month == today.month}
    shown_mondays = {cp.monday_of(x) for x in mdays} | {monday}
    return {
        "today": today.isoformat(), "selected": selected.isoformat(), "vue": vue if vue in VUES else None,
        "head": cv.header(state, coach), "strip": strip(state, shown_mondays, monday), "week": week, "month": mon_view,
        "detail": detail(selected, ctx, base), "pause": pause_line(ctx),
        "moving": {"id": moving.id, "what": f"{cp.title(moving.kind, moving.structure)} {hm(moving.minutes)}",
                   "hard": moving.kind in cp.HARD, "cls": cv.KIND_CLASS.get(moving.kind, "easy")} if moving else None,
        "ressenti": list(enumerate(cp.RESSENTI, start=1)),
        # the plan's sport and the other one (docs/coaching.md › « Le vélo »): a session added says which; the kinds
        # in the plan's words, each with its two words for the select that follows « Sport »
        "sport": co.plan_sport(state.plan), "sports": [(k, cp.SPORT_WORD[k]) for k in cp.SPORTS],
        "kinds": [(k, (cp.KINDS_BIKE if co.plan_sport(state.plan) == cp.BIKE else {**cp.KINDS, **KIND_CHOICE})[k])
                  for k in cp.EDITABLE],
        "kinds_run": cp.KINDS, "kinds_bike": cp.KINDS_BIKE,
        "build": BUILD_OPTIONS,
        # the athlete's pace by level, to sum a distance without a typed pace as the server does (read_built)
        "build_paces": {n: round(pace.by_level(ctx.critical).get(n) or cp.CUSTOM_PACE[n]) for n in cp.CUSTOM_LEVELS},
        "weekdays": list(JOURS),
        # the AI's adjustments of the day shown (plan_ai.adjustments: empty for a follower and while it is off)
        "adjustments": adjustments or [], "ai": ctx.ai,
    }


def run_ids(state: co.State, d: date | None, w: date | None, m: date | None) -> list[int]:
    """The activities whose laps the page draws: the runs of the days it shows (the week's and the month's)."""
    _sel, monday, month = anchors(state, d, w, m)
    days = set(month_days(month)) | {monday + timedelta(days=i) for i in range(7)}
    return sorted({run.id for run in state.runs if run.day in days})

