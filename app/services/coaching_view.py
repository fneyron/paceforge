"""Coaching: the words and numbers of a plan's sessions, from a plan in sync (coaching.State) — a session's target
(its pace and heart rate), what a run the plan read means (`run_card`), a session's lines (`_session`), a week's
« fait / prévu » and its one sentence, the start screen's first week, the follower's list. The calendar the page draws
is coaching_screen's, built on these (docs/coaching.md › « Les écrans »).
"""
import dataclasses
import math
import re
from datetime import date, timedelta

from app.services import coaching as co
from app.services import coaching_agenda as ag
from app.services import coaching_pace as pace
from app.services import coaching_plan as cp
from app.services import coaching_runs as runs_
from app.services import race_prep as rp
from app.services import viz
from app.services.heart_rate_zones import running_zones
from app.services.viz import JOURS, JOURS_L, MOIS, MOIS_L, NBSP, NNBSP, hm, hm_long

KIND_SHORT = {cp.FOOTING: "Footing", cp.LONG: "Longue", cp.QUALITY: "Séance", cp.HILLS: "Côtes", cp.RECUP: "Récup",
              cp.RACE: "Course"}
KIND_CLASS = {cp.FOOTING: "easy", cp.RECUP: "recup", cp.LONG: "long", cp.QUALITY: "hard", cp.HILLS: "hard",
              cp.RACE: "race"}
KIND_SHORT_BIKE = {cp.FOOTING: "Vélo", cp.LONG: "Longue vélo", cp.QUALITY: "Séance vélo", cp.HILLS: "Montées",
                   cp.RECUP: "Récup vélo", cp.RACE: "Course"}  # a ride in a word (docs/coaching.md › « Le vélo »)
LEGEND = (("easy", "Footing"), ("long", "Sortie longue"), ("hard", "Séance"), ("race", "Course"))
LEGEND_BIKE = (("easy", "Endurance"), ("long", "Sortie longue"), ("hard", "Séance"), ("race", "Course"))
BAR_SCALE_MIN = 60  # the start screen's week: the tallest bar is the longest session shown, 1 h at least
BAR_MIN = 22  # % of a column's room: a short session still shows
EXTRA_WORD = "Sortie"  # a run outside the plan, as a day's block reads
HARD_PAIR = "{a} et {b} : deux jours durs de suite."
UNDO = {co.DONE: "Annuler « fait »", co.MISSED: "Annuler « pas faite »"}
# which time the plan runs on, said once in the header: the race page's objective, the simulator's estimate, or —
# no prediction — a rough guess
TIME_WORD = {co.OBJECTIVE: "Objectif", co.ESTIMATE: "Estimation", co.ROUGH: "Environ"}
# the form (docs/coaching.md › « La forme »): the athlete reads why, with the way to Santé, never the number; a
# coach reads that the session was adapted, never why (no health word reaches a coach's page)
FORM_ATHLETE = "Séance allégée : récupération basse ce matin"
FORM_COACH = "Séance adaptée ce matin"
FORM_MOVED = "Séance reportée de {day}"
FORM_SUGGEST = "Récupération basse ce matin."
COACH_WEEK = "Semaine allégée."  # a week the form lightened, as a coach reads it
# the agenda (docs/coaching.md › « Mon agenda »): the athlete reads why a session changed day; a coach reads the
# times and that it moved, never that a day is full (nothing of the athlete's calendar reaches a coach)
MOVED = "{home} est plein : séance déplacée à {day}."
MOVED_COACH = "Séance déplacée de {home} à {day}."
MOVED_TICKET = "Séance déplacée de {home} : journée pleine."
MOVED_TICKET_COACH = "Séance déplacée de {home}."
ENDED = {co.PASSED: "{name} est derrière toi : {when}le plan continue sans course.",
         co.GONE: "{name} n’est plus dans tes courses : {when}le plan continue sans course."}
CHAINED = "{name} est derrière toi : {when}une semaine de récupération, puis le plan prépare {next}."
# the start screen's three intents (docs/coaching.md › « Les profils »): a word and an icon (what each does is said
# in « Comment ça marche »)
INTENT_CARDS = (
    (cp.ENTRETIEN, "Garder la forme", "heart"),
    (cp.PROGRESSER, "Progresser", "chart"),
    (cp.COURSE, "Préparer une course", "flag"),
)
# two days a week (docs/coaching.md › « Deux jours par semaine »): what the plan honestly says, in « Comment ça
# marche »
TWO_DAYS = ("Deux séances par semaine suffisent pour préparer un 10 km et progresser quand on court depuis peu.",
            "Pour aller plus loin, c’est une troisième séance, facile, qui aide le plus.")
SIDE_BY_SIDE = "Deux jours de suite : la séance rythmée devient un footing."
# the fixed session (docs/coaching.md › « La séance fixe »): the race week's line (the word its day carries in the
# calendar: its name's first word, short_title)
FIXED_RACE_WEEK = "Semaine de la course : ta séance fixe laisse la place au rappel du plan."
METHOD = (
    "Ton plan est en temps, pas en kilomètres. Il part de ton volume habituel (tes 4 dernières semaines de course) "
    "et monte d’environ 10 % par semaine ; une semaine sur quatre est plus légère.",
    "En haut, chaque barre est une semaine du plan, aussi haute que son temps prévu et colorée par sa phase (la "
    "légende est dessous) : touche-la pour ouvrir sa semaine.",
    "Ton niveau est lu sur tes 12 dernières semaines, jamais demandé. Si tu débutes : huit semaines en aisance "
    "d’abord, puis une séance de qualité courte par semaine au plus, et quatre jours de course au plus.",
    "Une sortie qui n’est pas la séance prévue : le plan la lit tout seul, séance dure ou sortie tranquille, "
    "d’après tes tours, ton cardio et ton allure, se met à jour et te dit ce qu’il a fait. Une séance dure compte "
    "comme une séance de qualité de la semaine : une autre peut devenir un footing ou changer de jour. Sur le "
    "jour de la sortie, « Corriger » change sa lecture.",
    "Une séance dure qui revient le même jour la plupart des semaines : le plan la garde ce jour-là et s’écrit "
    "autour. « Pas tous les … », sur ce jour, l’annule.",
    "Ta séance fixe (un club, un groupe) : le plan écrit ses séances autour, sans toucher à son jour ni à sa durée, "
    "et elle compte comme ta séance de qualité de la semaine.",
    "Un événement où tu as répondu « Je viens » compte comme ta séance du jour. S’il est assez long, il remplace ta "
    "sortie longue ; une course remplace ta séance de qualité ; les jours d’un stage restent au stage. Le reste de "
    "la semaine se réorganise autour. Sa durée est estimée d’après ta vitesse habituelle.",
    "Le plan se recalcule tout seul, à chaque ouverture de la page et chaque nuit : il relie tes sorties aux séances, "
    "allège la semaine suivante quand il le faut et réécrit les séances à venir que personne n’a touchées. Ce que tu "
    "as fait, modifié ou déplacé, il n’y touche jamais.",
    "Les chiffres d’une séance sont sa cible, tirée de tes données : l’allure, de ta vitesse critique, "
    "calculée sur tes meilleurs efforts du 400 m au 5 km des 16 dernières semaines ; le cardio, de ta FC "
    "max. Sans assez de sorties, rien n’est affiché, et la sensation reste le repère.",
    "Les allures valent sur le plat : en côte, il n’y en a pas. Sur une séance à répétitions, la cible est celle des "
    "efforts ; sur les efforts vifs, le cardio est celui de la fin de l’effort ; « max » sur un footing : pas plus "
    "vite que cette allure. Sur les efforts de moins de 3 minutes, seule la sensation compte : le cardio n’a pas le "
    "temps de monter.",
    "Aucune séance ne dépasse de plus de 10 % ta plus longue sortie des 30 derniers jours : la semaine peut alors "
    "demander un peu moins que prévu.",
    "La semaine, c’est surtout du facile : au moins 80 % du temps en aisance, une sortie longue, et une séance "
    "plus soutenue dès deux séances par semaine, jamais la veille ou le lendemain d’un autre jour dur.",
    "Deux jours par semaine : une séance avec du rythme, une sortie plus longue et facile. " + TWO_DAYS[0] + " "
    + TWO_DAYS[1] + " Deux jours de suite : la séance rythmée devient un footing.",
    "Jamais deux jours durs de suite, pas de séance de moins de 30 minutes, et seulement tes jours disponibles.",
    "Avant une course : deux semaines d’affûtage, le volume baisse et quelques efforts courts restent.",
    "Trois choix au départ : garder la forme, progresser (ton volume monte peu à peu), ou préparer une course (le "
    "plan monte jusqu’à elle). Garder la forme : le même volume chaque semaine (75 minutes au moins), sans semaine allégée, une séance "
    "rythmée courte et une sortie longue d’1 h 30 au plus. Progresser, ou une course sans temps visé : une seule "
    "séance de qualité par semaine ; deux, au plus, avec un temps visé.",
    "Le plan vise le temps de ta course : ton objectif, sinon l’estimation de sa page. Pour un trail, tes sorties "
    "longues visent aussi un dénivelé, qui monte au fil des semaines.",
    "Après chaque séance, dis comment c’était, de 1 (très facile) à 5 (très dur). Si le facile te paraît dur, ou si "
    "des séances sautent, la semaine suivante s’allège toute seule.",
    "« Adapter à ma forme » : si tu l’actives, le plan lit ta récupération de Santé chaque matin (VFC, sommeil, FC "
    "de repos) : basse, ta séance dure devient un footing et se décale. Une bonne récupération n’ajoute jamais rien. "
    "La personne qui suit ton plan ne voit jamais pourquoi.",
    "Tes sorties enregistrées cochent les séances du jour. Sans montre, touche « C’est fait ». Touche un jour pour "
    "voir ce qui était prévu et ce qui a été fait, noter ton ressenti, déplacer la séance ou dire que tu n’es pas "
    "disponible : le plan déplace alors la séance de ce jour. Avec une souris, tu peux aussi faire glisser une séance "
    "sur un autre jour.",
    "À vélo : choisis « Vélo » au départ. Le plan suit les mêmes règles avec des séances de cycliste — endurance, "
    "sortie longue, seuil (4 × 8 min), PMA (efforts de 4 min) et montées —, des semaines et des sorties longues plus "
    "longues qu’à pied, et il lit tes sorties vélo. Avec ta FTP (Réglages), les efforts ont une cible en watts. Dans "
    "un plan de course à pied, tu peux aussi ajouter une séance vélo : elle se coche avec ta sortie vélo du jour, "
    "sans compter dans tes semaines de course.",
    "Si tu relies ton agenda, chaque séance prend un créneau libre, hors réunions et rendez-vous ; un jour plein "
    "décale sa séance. Touche l’heure d’une séance pour en demander une autre. PaceForge n’en garde que tes heures "
    "occupées.",
)


def short_title(kind: str, structure: dict | None) -> str:
    """The one word a day of the calendar carries: the kind's, or the fixed session's (its name's first word:
    « Séance » for the name given by default)."""
    if cp.is_fixed(structure):
        return cp.title(kind, structure).split()[0]
    if cp.is_event(structure) and kind != cp.LONG:
        return cp.title(kind, structure)
    if cp.is_event(structure) and (structure or {}).get("race"):
        return KIND_SHORT[cp.RACE]
    return (KIND_SHORT_BIKE if cp.is_bike(structure) else KIND_SHORT).get(kind, kind)


# a quality session by its own name (the calendar's day, the start screen's first session)
NAME_BY_KEY = {"seuil": "Séance au seuil", "fartlek": "Fartlek", "intervalles": "Intervalles",
               "cotes_courtes": "Côtes courtes", "cotes_longues": "Côtes longues", "rappels": "Rappels",
               "v_seuil": "Vélo au seuil", "v_pma": "Vélo PMA", "v_montees": "Montées à vélo",
               "v_rappels": "Rappels à vélo"}


def session_name(row) -> str:
    """« Séance au seuil », « Côtes longues »; the plan's own name otherwise (« Footing », « Sortie longue », the
    fixed session's)."""
    return NAME_BY_KEY.get(str((row.structure or {}).get("key"))) or cp.title(row.kind, row.structure)


def week_label(monday: date) -> str:
    sunday = monday + timedelta(days=6)
    if monday.month == sunday.month:
        return f"{monday.day}–{sunday.day}{NBSP}{MOIS[monday.month - 1]}"
    return f"{monday.day}{NBSP}{MOIS[monday.month - 1]} – {sunday.day}{NBSP}{MOIS[sunday.month - 1]}"


def hr_rows(reference: float | None) -> list[dict] | None:
    """The app's five heart-rate zones for a known maximum (heart_rate_zones), else None."""
    if not reference:
        return None
    zones = running_zones(reference)
    return zones["rows"] if zones.get("ready") else None


def feel(kind: str, structure: dict | None) -> str:
    """What to feel, by the talk test: said only when the session has no number to aim at (owner, 24 Nov 2026:
    « on veut de vrai cible »), so nobody is left without guidance."""
    level = cp.main_level(kind, structure)
    text = cp.FEEL.get(level, cp.FEEL[2])
    if kind in (cp.QUALITY, cp.HILLS):
        text = {3: "Efforts soutenus : quelques mots, pas des phrases.",
                4: "Efforts vifs : parler devient impossible."}.get(level, text)
    return rp.fr(text) or text


# la cible (docs/coaching.md › « L’intensité »): a session's target, read from the athlete's own data — a pace from
# their critical speed (coaching_pace), a heart-rate range from their maximum — shown large inside the ticket while
# the session is to do (or missed); nothing when the data is not enough, never a default
TARGET_SHORT = "À la sensation : l’effort est trop court pour le cardio."
TARGET_SHORT_PACED = "Cardio : à la sensation, l’effort est trop court."  # beside a pace
TARGET_MISSING = "Confirme ta FC max"
TARGET_EFFORTS = "pendant les efforts"
FLAT = "sur le plat"
MAX_HR_HREF = "/settings#max-heart-rate"
PACE_STEP = 5  # choix pratique: a pace said to 5 s


def _bloc(structure: dict | None) -> tuple[float, int] | None:
    """(minutes of one effort, its level) of a structured session's repetitions, else None."""
    for step in (structure or {}).get("steps", []):
        if step.get("t") == "bloc":
            try:
                return float(step.get("effort") or 0), int(step.get("level", 3))
            except (TypeError, ValueError):
                return None
    return None


def pace_label(seconds: float) -> str:
    """« 4:35 » (min:s per km, to PACE_STEP)."""
    s = int(PACE_STEP * round(seconds / PACE_STEP))
    return f"{s // 60}:{s % 60:02d}"


def pace_range(fast: float, slow: float) -> str:
    a, b = pace_label(fast), pace_label(slow)
    return a if a == b else f"{a}–{b}"


def _pace_aria(text: str) -> str:
    """« 4:35–4:50 » as a screen reader says it: « 4 min 35 à 4 min 50 »."""
    return " à ".join(f"{m} min {s}" if s != "00" else f"{m} min" for m, s in
                      (part.split(":") for part in text.split("–")))


def hr_range(kind: str, structure: dict | None, reference: float | None) -> str | None:
    """The heart-rate range of a session, « 160–172 » (bpm), from a known maximum: the app's zones for the levels 1
    to 3 (cp.HR_ZONES), 90–95 % for « vite » efforts of LAG_MIN or more (cp.HR_FAST); None for shorter efforts, the
    fixed session, the race, or without a maximum."""
    if not reference or cp.is_held(structure) or kind == cp.RACE:
        return None
    bloc = _bloc(structure)
    if bloc is not None and bloc[0] < cp.LAG_MIN:
        return None
    level = bloc[1] if bloc is not None else cp.main_level(kind, structure)
    if level >= 4:
        if bloc is None:
            return None
        lo, hi = (math.ceil(reference * p / 100) for p in cp.HR_FAST)
        return f"{lo}–{hi}"
    rows, span = hr_rows(reference), cp.HR_ZONES.get(level)
    return f"{rows[span[0] - 1]['low']}–{rows[span[1] - 1]['high']}" if rows and span else None


# a ride's power (docs/coaching.md › « Le vélo »): Coggan's zones in % of the FTP (endurance 56–75 %, threshold
# 91–105 %, VO2max 106–120 %; a recovery under 55 %) — a practitioners' convention; the FTP itself stands for the
# maximal lactate steady state closely enough in trained cyclists (Borszcz 2019). None without an FTP.
POWER = {1: (0, 55), 2: (56, 75), 3: (91, 105), 4: (106, 120)}
POWER_STEP = 5  # choix pratique: watts said to 5 W


def power_range(level: int, ftp: float | None) -> str | None:
    """« 230–255 » (W) for a level from the FTP; level 1: « 150 » (at most); None without an FTP."""
    if not ftp or ftp <= 0:
        return None
    lo, hi = POWER.get(level, POWER[2])
    w_lo, w_hi = (int(POWER_STEP * round(ftp * p / 100 / POWER_STEP)) for p in (lo, hi))
    return f"{w_hi}" if lo == 0 else f"{w_lo}–{w_hi}"


def _power_value(level: int, ftp: float | None) -> dict | None:
    text = power_range(level, ftp)
    if text is None:
        return None
    capped = level <= 1
    label = "Puissance"
    aria = f"{label} : " + (f"{text} watts au plus" if capped else f"{text.replace('–', ' à ')} watts")
    return {"label": label, "value": text, "unit": "W", "aria": aria, "pre": "max" if capped else None}


def target(kind: str, structure: dict | None, *, reference: float | None = None,
           critical: pace.Critical | None = None, goal: cp.Goal | None = None,
           ftp: float | None = None) -> dict | None:
    """A session's target: {"efforts": the target is the efforts' (a structured session), "vals": [{"label",
    "value", "unit", "aria"}] — a pace and/or a heart-rate range —, "note": the short efforts' line, "hr": whether a
    heart-rate target would show with a maximum}; None when the session has none (the fixed session: its content is
    the club's; a trail race; a race without an objective).
    - a pace only on flat ground: the quality sessions (never the hills), the easy runs, a long run without a climb
      to aim at, « sur le plat »; efforts under LAG_MIN keep the pace of their level and no heart rate;
    - the race: a road race with an objective, its average pace (plain arithmetic), no heart rate (its intensity
      depends on its length)."""
    if cp.is_held(structure):
        return None
    bike = cp.is_bike(structure)
    if bike:  # a ride: no pace (a run's), a power from the FTP when one is known
        critical = None
    values: list[dict] = []

    def add_pace(label: str, text: str, pre: str | None = None) -> None:
        values.append({"label": label, "value": text, "unit": "/km", "aria": f"{label} : {_pace_aria(text)} au km",
                       "pre": pre})

    if kind == cp.RACE:
        if bike or goal is None or goal.trail or goal.time_kind != co.OBJECTIVE:
            return None
        seconds = pace.race_pace(goal.km, goal.race_minutes)
        if seconds is None:
            return None
        add_pace("Allure de course", pace_label(seconds))
        return {"efforts": False, "vals": values, "note": None, "hr": False}
    bloc = _bloc(structure)
    level = bloc[1] if bloc is not None else cp.main_level(kind, structure)
    watts = _power_value(level, ftp) if bike else None
    if bloc is not None and bloc[0] < cp.LAG_MIN:  # no heart rate; on flat ground the pace of the effort's level (H)
        if watts:
            values.append(watts)
        if critical is not None and kind == cp.QUALITY and level >= 3:
            add_pace(f"Allure, {FLAT}", pace_range(*(pace.vo2max(critical) if level >= 4 else pace.threshold(critical))))
        said = TARGET_SHORT_PACED if values else TARGET_SHORT
        return {"efforts": True, "vals": values, "note": rp.fr(said) or said, "hr": False}
    climb = bool((structure or {}).get("climb"))
    if critical is not None:
        if bloc is not None and kind == cp.QUALITY and level >= 4:
            add_pace(f"Allure, {FLAT}", pace_range(*pace.vo2max(critical)))
        elif bloc is not None and kind == cp.QUALITY and level == 3:
            add_pace(f"Allure, {FLAT}", pace_range(*pace.threshold(critical)))
        elif bloc is None and kind in (cp.FOOTING, cp.RECUP, cp.LONG) and level <= 2 and not climb:
            add_pace(f"Pas plus vite que, {FLAT}", pace_label(pace.easy_cap(critical)), pre="max")
        elif bloc is None and kind == cp.FOOTING and level == 3:  # a footing a person made « soutenu »
            add_pace(f"Allure, {FLAT}", pace_range(*pace.threshold(critical)))
    if watts:
        values.append(watts)
    hr_rule = (bloc is not None and level >= 4) or (level in cp.HR_ZONES)
    hr = hr_range(kind, structure, reference)
    # a target the AI adjustment set (services/plan_ai: inside the athlete's own bands, plan_ai_rules), in place of
    # the band's; its heart rate only where a heart rate is shown at all (never to the person who follows the plan)
    cible = (structure or {}).get("cible") or {}
    if cible.get("pace") and len(cible["pace"]) == 2:
        values = [v for v in values if v["unit"] != "/km"]
        add_pace(f"Allure, {FLAT}", pace_range(*cible["pace"]))
    if cible.get("hr") and len(cible["hr"]) == 2 and reference:
        hr = f"{int(cible['hr'][0])}–{int(cible['hr'][1])}"
    if hr:
        label = "Cardio en fin d’effort" if bloc is not None and level >= 4 else "Cardio"
        values.append({"label": label, "value": hr, "unit": "bpm", "aria": f"{label} : {hr.replace('–', ' à ')} bpm",
                       "pre": None})
    if not values and not hr_rule:
        return None
    return {"efforts": bloc is not None, "vals": values, "note": None, "hr": hr_rule}


def target_line(t: dict | None) -> str | None:
    """The target in one line (the calendar feed): « Cible pendant les efforts : 4:35–4:50 /km sur le plat, 160–172
    bpm. »"""
    if not t:
        return None
    if t["note"] and not t["vals"]:
        return t["note"]
    said = []
    for v in t["vals"]:
        if v["unit"] == "bpm":
            said.append(f"{v['value']}{NNBSP}bpm")
        elif v["unit"] == "W":
            said.append(("au plus " if v.get("pre") == "max" else "") + f"{v['value']}{NNBSP}W")
        elif v["label"].startswith("Pas plus vite"):
            said.append(f"pas plus vite que {v['value']}{NNBSP}/km {FLAT}")
        elif v["label"] == "Allure de course":
            said.append(f"allure de course {v['value']}{NNBSP}/km")
        else:
            said.append(f"{v['value']}{NNBSP}/km {FLAT}")
    if not said:
        return None
    text = (f"Cible {TARGET_EFFORTS} : " if t["efforts"] else "Cible : ") + ", ".join(said) + "."
    if t["note"]:
        text += " " + t["note"]
    return rp.fr(text) or text


def guidance(kind: str, structure: dict | None, reference: float | None = None,
             critical: pace.Critical | None = None, goal: cp.Goal | None = None, ftp: float | None = None) -> str:
    """One line (the calendar feed's description): the target alone when it carries a number (a pace, a heart
    rate); without one, the feel, then the target's note when there is one."""
    t = target(kind, structure, reference=reference, critical=critical, goal=goal, ftp=ftp)
    line = target_line(t)
    if t and t["vals"] and line:
        return line
    text = feel(kind, structure)
    return f"{text} {line}" if line else text


def countdown(goal: cp.Goal, today: date, intent: str | None = None) -> str:
    if goal.race_day is None:
        return "Garder la forme" if intent == cp.ENTRETIEN else "Progresser, sans course"
    k = (goal.race_day - today).days
    if k < 0:
        return f"Course passée · {goal.name}"
    return f"{rp.j_label(-k)} · {goal.name}"


def road_head(goal: cp.Goal, today: date, intent: str | None = None) -> tuple[str, str | None]:
    """The road's heading: (« J‑54 », « Trail des Crêtes ») before a race; its intent's word without one
    (« Progresser », « Garder la forme »)."""
    if goal.race_day is None:
        return ("Garder la forme", None) if intent == cp.ENTRETIEN else ("Progresser", None)
    k = (goal.race_day - today).days
    return ("Course passée" if k < 0 else rp.j_label(-k)), goal.name


def goal_time(goal: cp.Goal, coach: bool = False) -> dict | None:
    """« 6h30 »: the time the plan runs on, said once, with where it comes from for a screen reader (« Objectif »,
    « Estimation », « Environ ») and the way to the race page (the athlete's own: a coach reads the time only)."""
    if goal.race_day is None or not goal.race_minutes or goal.time_kind not in TIME_WORD:
        return None
    return {"label": hm(goal.race_minutes), "word": TIME_WORD[goal.time_kind],
            "href": f"/simulator/routes/{goal.route_id}" if goal.route_id and not coach else None}


def chained_line(state: co.State) -> str | None:
    """The plan went on from its race to the next one (services/coaching.follow_goal): said through its recovery
    week."""
    start = state.plan.start_monday
    entry = (state.plan.adaptations or {}).get(start.isoformat()) or {}
    if entry.get("reason") != cp.RECOVERY or state.clock.today >= start + timedelta(weeks=1):
        return None
    when = "dès lundi, " if start > state.clock.today else ""
    return rp.fr(CHAINED.format(name=entry.get("after") or "Ta course", when=when,
                                next=state.goal.name or "ta prochaine course"))


def ended_line(state: co.State) -> str | None:
    """The one line of a plan that lost its race (deleted, or behind): it goes on without one from next Monday."""
    ended = co.goal_ended(state.plan)
    if ended is None or ended["ended"] not in ENDED:
        return chained_line(state)
    when = "dès lundi, " if ended["from"] > state.clock.today else ""
    return rp.fr(ENDED[ended["ended"]].format(name=ended["name"] or "Ta course", when=when))


def climb_of(row) -> int | None:
    """The climb a session aims at (a trail race's long run or long-hill session), in metres."""
    try:
        value = int((row.structure or {}).get("climb") or 0)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


DESCENT_WORDS = {cp.DESCENT_RUN: "descentes courues", cp.DESCENT_EASY: "descentes en souplesse"}


def climb_line(row) -> str | None:
    """« vise 800 m D+ », and how to run the descents when the plan says it (cp.with_climb)."""
    target = climb_of(row)
    if not target:
        return None
    how = DESCENT_WORDS.get(str((row.structure or {}).get("descent")))
    return f"vise {viz.dplus(target)}, {how}" if how else f"vise {viz.dplus(target)}"


def _activity(run, link: bool, climb: int | None = None) -> dict:
    """An activity's own figures on one line; `climb`: the session's climb target, said against the run's."""
    parts = []
    if run.km > 0:
        parts.append(f"{viz.fr_num(run.km, 1)}{NNBSP}km")
    parts.append(hm(run.minutes))
    if climb:
        parts.append(f"{viz.dplus(run.dplus)} sur {viz.dplus(climb)} visés")
    elif run.dplus >= 1:
        parts.append(viz.dplus(run.dplus))
    return {"id": run.id, "name": run.name or "Sortie", "line": " · ".join(parts),
            "href": f"/activity/{run.id}" if link else None}


def clock_time(minutes: int) -> str:
    """A time of day: 735 → « 12 h 15 » (a duration is « 1h05 »: the two never read alike)."""
    minutes %= 24 * 60
    return f"{minutes // 60}{NNBSP}h{NNBSP}{minutes % 60:02d}"


def slot_label(row) -> str | None:
    """« 12 h 15 – 13 h 20 »: the time a session was given, its start to its end."""
    if row.slot_min is None:
        return None
    return f"{clock_time(row.slot_min)} – {clock_time(row.slot_min + row.minutes)}"


def _other_slot(row, state: co.State) -> bool:
    """Whether « Autre créneau » has another free time to offer for this session."""
    if (state.agenda is None or row.status != co.PLANNED or row.day < state.clock.today or row.kind == cp.RACE
            or cp.is_held(row.structure)):  # the fixed session's hour is the athlete's, an event's its own
        return False
    local = state.clock.now.astimezone(state.clock.zone)
    return ag.next_slot(row, state.agenda, state.plan, state.clock.today, local.hour * 60 + local.minute,
                        state.usual) is not None


def _moved(r) -> bool:
    """A session still to do that the agenda sent to another day (its own day was full)."""
    return (r.status == co.PLANNED and r.auto_day is not None and r.auto_day != r.day and not r.pinned
            and r.origin == "auto" and not r.form and not co.marked(r))


def moved_line(row, coach: bool = False) -> str | None:
    """The ticket's line of a session the agenda moved: « Séance déplacée de mardi : journée pleine. » (a follower
    reads only that it moved, never that a day is full)."""
    if not _moved(row):
        return None
    text = (MOVED_TICKET_COACH if coach else MOVED_TICKET).format(home=JOURS_L[row.auto_day.weekday()])
    return rp.fr(text) or text


def _form(row, state: co.State, coach: bool, sante: str = "/sante") -> dict | None:
    """What a session the form touched says: lightened on a low morning — to the athlete why, with the way to Santé
    (`sante`: a follower the athlete shows their recovery to reads it too, with the way to « Santé de <Prénom> ») and
    where the session went; to another follower only that it was adapted — or moved here from that morning."""
    if not row.form:
        return None
    today, monday = state.clock.today, cp.monday_of(row.day)
    week = [r for r in state.rows if r.form and r.status != co.CANCELLED and cp.monday_of(r.day) == monday]
    then = "" if row.day == today else "-là"
    if row.form == cp.LIGHTENED:
        if coach:
            return {"text": FORM_COACH + then, "href": None, "moved": None}
        to = next((r for r in week if r.form == cp.MOVED and r.day > row.day), None)
        return {"text": rp.fr(FORM_ATHLETE + then), "href": sante,
                "moved": f"La séance prévue passe à {JOURS_L[to.day.weekday()]}." if to else None}
    if row.form == cp.MOVED:
        origin = next((r for r in reversed(week) if r.form == cp.LIGHTENED and r.day < row.day), None)
        if origin is not None:
            return {"text": FORM_MOVED.format(day=JOURS_L[origin.day.weekday()]), "href": None, "moved": None}
    return None


# a run that was not the session planned (docs/coaching.md › « Les séances et les activités »): the card's words, the
# line a session it changed carries on its ticket, and the line of the week it concerns (the follower reads the two
# last, never the card)
RUN_NOT = "Ce n’est pas cette séance"
RUN_AS = {runs_.HARD: "comptée comme une séance dure", runs_.EASY: "comptée comme une sortie tranquille"}
RUN_FLIP = {runs_.HARD: "C’était une sortie tranquille", runs_.EASY: "C’était une séance dure"}
# a hard session the same weekday most weeks (coaching_runs.habit): what the plan did, and its one way back
RUN_HABIT = "Le plan garde une séance dure chaque {day}."
RUN_HABIT_BACK = "Pas tous les {days}"
# what the plan changed after a run read hard, one short sentence each (said only when it changed something)
RUN_SAID = {"eased": "{Day} devient un footing", "recup": "{Day} devient une récup",
            "reps": "{Day} garde moins de répétitions", "moved": "La séance de {day} passe à {to}",
            "postponed": "La séance de {day} passe à {to}"}
WHY_TICKET = {"eased": "Footing : la séance dure de {decl} compte pour la semaine.",
              "recup": "Récup : lendemain de la séance dure de {decl}.",
              "reps": "Moins de répétitions : la séance dure de {decl} compte pour la semaine.",
              "moved": "Séance reportée de {frm}, lendemain de la séance dure de {decl}.",
              "swapped": "Séance déplacée de {frm}.", "postponed": "Séance reportée de {frm}."}
WHY_WEEK = {"eased": "{Day} devient un footing : la séance dure de {decl} compte pour la semaine.",
            "recup": "{Day} devient une récup : c’est le lendemain de la séance dure de {decl}.",
            "reps": "{Day} garde moins de répétitions : la séance dure de {decl} compte pour la semaine.",
            "moved": "{Frm} est le lendemain de la séance dure de {decl} : sa séance passe à {day}."}
OF_KIND = {cp.FOOTING: "du footing", cp.RECUP: "de la récup", cp.LONG: "de la sortie longue",
           cp.QUALITY: "de la séance", cp.HILLS: "de la séance de côtes", cp.RACE: "de la course"}
OF_KEY = {"fartlek": "du fartlek", "seuil": "de la séance au seuil", "intervalles": "des intervalles",
          "cotes_courtes": "des côtes courtes", "cotes_longues": "des côtes longues", "rappels": "des rappels",
          "v_seuil": "de la séance au seuil", "v_pma": "de la séance PMA", "v_montees": "des montées",
          "v_rappels": "des rappels"}
# a quality session by its own name, after « au lieu de » — and the pronoun that says where it goes:
# (« tes intervalles », « ils passent », « les »)
YOUR_KEY = {"fartlek": ("ton fartlek", "il passe", "l’"), "seuil": ("ta séance au seuil", "elle passe", "l’"),
            "intervalles": ("tes intervalles", "ils passent", "les "),
            "cotes_courtes": ("tes côtes courtes", "elles passent", "les "),
            "cotes_longues": ("tes côtes longues", "elles passent", "les "),
            "rappels": ("tes rappels", "ils passent", "les "),
            "v_seuil": ("ta séance au seuil", "elle passe", "l’"), "v_pma": ("ta séance PMA", "elle passe", "l’"),
            "v_montees": ("tes montées", "elles passent", "les "), "v_rappels": ("tes rappels", "ils passent", "les ")}
YOUR_SESSION = ("ta séance", "elle passe", "l’")
THE_EASY = {cp.FOOTING: "le footing prévu", cp.RECUP: "la récup prévue"}  # a run of its duration, read hard
WEEKDAYS_PLURAL = ("lundis", "mardis", "mercredis", "jeudis", "vendredis", "samedis", "dimanches")


def _wd(value) -> str:
    """The weekday of an ISO date (or a date), in words."""
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return JOURS_L[day.weekday()]


def why_line(row) -> str | None:
    """The line a session changed by a run's answer carries on its ticket (« Footing : la séance dure de mercredi
    compte pour la semaine. »); said the same to the athlete and to the person who follows the plan."""
    why = (row.structure or {}).get("why")
    if not isinstance(why, dict) or why.get("what") not in WHY_TICKET:
        return None
    try:
        text = WHY_TICKET[why["what"]].format(decl=_wd(why.get("decl") or row.day), frm=_wd(why.get("from") or row.day))
    except (TypeError, ValueError):
        return None
    return rp.fr(text) or text


def _of_session(was: dict) -> str:
    """« du footing de 40 min », « de ta séance fixe de 1h15 »: the session planned, after « au lieu »."""
    structure, minutes = was.get("structure"), int(was.get("minutes") or 0)
    if cp.is_fixed(structure):
        name = cp.title(cp.QUALITY, structure)
        return (f"de ta {name[:1].lower()}{name[1:]} de {hm(minutes)}" if name.lower().startswith("séance ")
                else f"de ta séance « {name} » de {hm(minutes)}")
    named = OF_KEY.get(str((structure or {}).get("key")))
    return f"{named or OF_KIND.get(str(was.get('kind')), 'de la séance')} de {hm(minutes)}"


def run_when(day: date, today: date) -> str:
    """« Aujourd’hui », « Hier », « Mercredi », « Mercredi dernier » (a week ago, the same weekday as today)."""
    gap = (today - day).days
    if gap >= 7:
        return f"{JOURS_L[day.weekday()].capitalize()} dernier"
    return day_word_title(day, today)


def _your_session(was: dict) -> tuple[str, str, str]:
    structure = was.get("structure") or {}
    if was.get("kind") == cp.HILLS and structure.get("key") not in YOUR_KEY:
        return ("ta séance de côtes", "elle passe", "l’")
    return YOUR_KEY.get(str(structure.get("key")), YOUR_SESSION)


def _sentence(text: str) -> str:
    text = text[:1].upper() + text[1:]
    return rp.fr(text) or text


def run_card(state: co.State, card: "runs_.Card") -> dict:
    """The notice at the top for a run the plan read by itself: one sentence — what happened and how it was read
    (« Hier, 1h35 au lieu du fartlek de 45 min : comptée comme une séance dure. ») —, a second short one only when
    the plan changed something (« Jeudi devient une récup. », or, when it just kept that weekday's hard session as
    a fixed session (coaching_runs.habit), « Le plan garde une séance dure chaque mercredi. »); the ressenti; behind
    « Corriger », the ways back: the reading flipped, « Pas tous les mercredis », « Ce n’est pas cette séance » (a
    run linked to the day's session) or « C’est ma séance de … » (a run on a day with no session); « × »."""
    run, today, a = card.run, state.clock.today, card.answer or {}
    head = f"{run_when(run.day, today)}, {hm(int(round(run.minutes)))}"
    what, case = str(a.get("what") or runs_.EASY), a.get("case") or card.case
    planned = (a.get("was") or (runs_.snapshot(card.row) if card.row is not None else None)) \
        if case in (runs_.MISFIT, runs_.MISSED, runs_.BRISK) else None
    report, recur = a.get("report") or {}, a.get("recur") or {}
    said = back = None
    if what == runs_.EASY and planned and report.get("state") in (runs_.YES, runs_.NONE):
        mine, goes, them = _your_session(planned)
        if report.get("state") == runs_.YES:
            title = f"{head} tranquille au lieu de {mine} : {goes} à {_wd(report['to'])}."
        else:
            title = f"{head} tranquille au lieu de {mine} : aucun autre jour ne peut {them}accueillir cette semaine."
    else:
        if case == runs_.BRISK and what == runs_.HARD and planned:
            first = f"{head}, plus soutenu que {THE_EASY.get(str(planned.get('kind')), 'la séance prévue')} : {RUN_AS[what]}"
        elif case == runs_.BRISK:
            first = f"{head} : {RUN_AS[what]}"
        elif planned:
            first = f"{head} au lieu {_of_session(planned)} : {RUN_AS[what]}"
        else:
            first = f"{head} sans séance prévue : {RUN_AS[what]}"
        title = first + "."
        if what == runs_.HARD:
            if runs_.habit_kept(state.plan, a):
                said = RUN_HABIT.format(day=JOURS_L[int(recur["day"])])
                back = RUN_HABIT_BACK.format(days=WEEKDAYS_PLURAL[int(recur["day"])])
            else:
                parts = [RUN_SAID[x["what"]].format(day=_wd(x["day"]), Day=_wd(x["day"]).capitalize(),
                                                    to=_wd(x.get("to") or x["day"]))
                         for x in runs_.said_changes(a) if x.get("what") in RUN_SAID]
                said = (NBSP + "; ").join(parts[:1] + [x[:1].lower() + x[1:] for x in parts[1:]]) + "." \
                    if parts else None
    holder = card.holder
    out: dict | None = None
    if case in (runs_.MISFIT, runs_.BRISK) and card.row is not None:
        out = {"not": RUN_NOT}
    elif case == runs_.FREE:
        live = [r for r in state.rows if r.status != co.CANCELLED and r is not holder]
        attach = _attach(run, live, today)
        out = {"attach": attach} if attach else None
    return {"run": run.id, "day": run.day.isoformat(), "title": _sentence(title),
            "said": (rp.fr(said) or said) if said else None, "back": back,
            "flip": RUN_FLIP.get(what), "out": out,
            "row": holder.id if holder is not None and holder.status == co.DONE else None,
            "ressenti": holder.ressenti if holder is not None else None}


# what the pages call the person who follows a plan when no first name can sign for them (the word « coach » is
# never shown: the plan is automatic, nobody needs a coach to have one)
FOLLOWER = "la personne qui suit ton plan"
COMMENT = "Commentaire"
# « Comment ça marche »: what a follower never reads, said while the athlete shows nobody their heart rate and
# recovery; once they show someone, the true sentence (routers/coaching._tools)
NEVER_WHY = "La personne qui suit ton plan ne voit jamais pourquoi."
SHARED_WHY = "Seules les personnes à qui tu montres ton cardio et ta récupération voient pourquoi."


def follower_sante(athlete_id: int) -> str:
    """« Santé de <Prénom> »: the athlete's Santé as a follower they show it to reads it (routers/coaching)."""
    return f"/coaching/athletes/{athlete_id}/sante"


def _target(row, state: co.State, reference: float | None, critical, coach: bool,
            ftp: float | None = None) -> dict | None:
    """The ticket's target while the session is to do (or missed; once done the ticket says what was run): its bare
    values (each with its whole meaning for a screen reader), or — nothing to show — the line that leads to the
    maximum heart rate (the athlete's own, never a follower's: a follower never reads a heart rate). None when the
    ticket shows nothing (the short efforts' line is the calendar feed's only; « Comment ça marche » explains)."""
    if row.status not in (co.PLANNED, co.MISSED):
        return None
    t = target(row.kind, row.structure, reference=None if coach else reference, critical=critical, goal=state.goal,
               ftp=ftp)
    if t is None:
        return None
    missing = TARGET_MISSING if not coach and not t["vals"] and not t["note"] and t["hr"] else None
    if not t["vals"] and not missing:
        return None
    return {**t, "missing": missing, "href": MAX_HR_HREF,
            "aria": "Cible " + TARGET_EFFORTS if t["efforts"] else "Cible"}


def _session(row, state: co.State, reference, runs_by_id: dict, coach: bool, names: dict | None = None,
             critical=None, health: bool = False, ftp: float | None = None) -> dict:
    """`names`: {"athlete": first name, "follower": the first name of the one person who follows the plan, None
    when there are several or none} — a session someone else changed, or a comment, is signed with a first name.
    `reference`: the athlete's maximum heart rate; `critical`: their critical speed (coaching_pace). `health`: a
    follower the athlete shows their heart rate and recovery to — the form's reason and the low morning's line too
    (read-only: never an action of the athlete's)."""
    health = coach and health
    sees = not coach or health
    today = state.clock.today
    names = names or {}
    follower, athlete = names.get("follower"), names.get("athlete") or "l’athlète"
    run = runs_by_id.get(row.activity_id) if row.activity_id else None
    planned = row.status == co.PLANNED
    # the structure in words, then the climb to aim at while the session is still to do (once done, the activity's
    # line says it against the run's own climb)
    said = [cp.describe(row.kind, row.structure), climb_line(row) if planned else None]
    text = " · ".join(x for x in said if x)
    # how hard it is, at a glance: a steady effort is one of four levels (a gauge); a structured session keeps its
    # profile, block by block
    profile = viz.intensity_profile(row.structure)
    steady = profile is None or len(profile["blocks"]) < 2
    level = cp.main_level(row.kind, row.structure)
    can_tick = not coach and row.day <= today and run is None and row.status != co.CANCELLED
    # the ticket's large duration: the time run once done (the run's, else the one ticked by hand), with the time
    # planned beside it when they differ; the race's time is the road's (« Objectif 5h00 »): printed once
    did = (run.minutes if run is not None else row.done_minutes) if row.status == co.DONE else None
    shown = int(round(did)) if did else row.minutes  # the time run once done, else the time planned
    timed_race = row.kind == cp.RACE and goal_time(state.goal) is not None
    aim = _target(row, state, reference, critical, coach, ftp)
    form = _form(row, state, not sees, sante=follower_sante(state.plan.user_id) if health else "/sante")
    why = why_line(row)
    moved = moved_line(row, coach) if planned else None
    edited = ({"coach": f"Modifiée par {follower or FOLLOWER}", "athlete": "Modifiée par toi"}.get(row.origin)
              if not coach else {"coach": "Modifiée par toi", "athlete": f"Modifiée par {athlete}"}.get(row.origin))
    # under the ticket, at most one line about what changed for this session: the form's, a run's answer's, the
    # agenda's, else who changed it
    if form:
        change = {"text": form["text"] + (". " + form["moved"] if form["moved"] else ""), "href": form["href"]}
    elif why or moved:
        change = {"text": why or moved, "href": None}
    elif edited and planned:
        change = {"text": edited, "href": None, "quiet": True}
    else:
        change = None
    return {
        "id": row.id, "kind": row.kind, "title": cp.title(row.kind, row.structure),
        # a ride (docs/coaching.md › « Le vélo »): its own mark on the ticket
        "bike": cp.is_bike(row.structure),
        # the race's time is the header's (« Objectif 6h30 »): printed once
        "duration": "" if timed_race else hm(row.minutes),
        "planned_said": f"prévu {hm(row.minutes)}" if did and shown != row.minutes else None,
        "minutes": row.minutes, "cls": KIND_CLASS.get(row.kind, "easy"), "status": row.status,
        "text": text[:1].upper() + text[1:], "profile": None if steady else profile,
        "gauge": {"level": level, "aria": f"Effort {cp.LEVELS.get(level, '')} : niveau {level} sur 4"} if steady
        else None,
        # the talk test only when the target has no number (a pace, a heart rate): numbers are the guidance
        "feel": None if aim and aim.get("vals") else feel(row.kind, row.structure),
        "target": aim, "edited": edited, "change": change,
        "comment_by": follower or COMMENT,
        "activity": _activity(run, link=not coach, climb=climb_of(row)) if run else None,
        # a run that does not look like the session (co.FIT): said, with the way to take it back out of the plan
        "misfit": f"{hm(int(round(run.minutes)))} au lieu de {hm(row.minutes)}"
        if run is not None and co.misfit(row, run) else None,
        "can_unlink": not coach and run is not None and row.status == co.DONE and row.kind != cp.RACE,
        "done_manual": hm(row.done_minutes) if row.status == co.DONE and run is None and row.done_minutes else None,
        "done_min": row.done_minutes, "ressenti": row.ressenti, "note": row.note, "coach_comment": row.coach_comment,
        # the agenda: the time the session was given (a coach reads it too); for the athlete, the way to another
        # free time
        "slot": slot_label(row) if planned else None,
        "can_slot": not coach and _other_slot(row, state),
        "form": form,
        # a session a run's answer changed: why, on its own ticket (the follower reads it too)
        "why": why,
        # a low morning and a hard session the plan does not change by itself (pinned, or a coach's): the athlete
        # is offered to lighten it — never shown to a coach
        "suggest": FORM_SUGGEST if (sees and planned and row.day == today and today in state.low
                                    and row.kind in co.HARD_KINDS and not row.form
                                    and not cp.is_event(row.structure)) else None,
        # one main action, « C’est fait »; the rest is quiet: « Pas faite » while it is still to do, and the way
        # back from a tick made by hand
        "can_tick": can_tick, "can_done": can_tick and row.status != co.DONE,
        "can_missed": can_tick and row.status == co.PLANNED,
        "undo": UNDO.get(row.status) if can_tick and (row.status == co.DONE or (
            row.status == co.MISSED and row.manual)) else None,
        # « Déplacer »: any session still to do; one missed earlier this week is « reportée »
        "can_move": co.movable(row, today), "move_word": "Reporter" if row.status == co.MISSED else "Déplacer",
        "can_edit": planned and row.kind != cp.RACE and not cp.is_event(row.structure) and (coach or row.day >= today),
        "race_href": f"/simulator/routes/{state.goal.route_id}" if row.kind == cp.RACE and state.goal.route_id
        and not coach else None,
    }


def bar_height(minutes: float, scale: float) -> int:
    """A session's bar on the start screen's week, in % of its column: its duration against the longest shown."""
    return int(min(100, max(BAR_MIN, round(100 * minutes / max(scale, 1)))))


def tile_label(minutes: float) -> str:
    """What a tile carries, short: « 40′ », « 1h55 », « 2h »."""
    m = int(round(minutes))
    if m < 60:
        return f"{m}′"
    return f"{m // 60}h{m % 60:02d}" if m % 60 else f"{m // 60}h"


def hard_neighbours(rows: list, today: date) -> list[tuple[date, date]]:
    """The pairs of days in a row, from today on, that each hold a hard session still to do (coaching_plan.HARD).
    The generator never makes one; a person moving a session may: the calendar says so, and lets them."""
    days = sorted({r.day for r in rows if r.status == co.PLANNED and r.kind in cp.HARD and r.day >= today})
    return [(x, y) for x, y in zip(days, days[1:], strict=False) if (y - x).days == 1]


def hard_days(live: list, moving) -> frozenset[date]:
    """The days that hold a hard session other than the one being moved (planned or done): its neighbours there
    would make two hard days side by side."""
    return frozenset(r.day for r in live if r is not moving and r.kind in cp.HARD and r.status in (co.PLANNED, co.DONE))


def drop(day: date, moving, today: date, free: frozenset, hard: frozenset) -> tuple[bool, bool]:
    """Whether `day` takes the session being moved (services/coaching.move: from today on, or an earlier day of
    this week that holds a run no session took), and whether it would sit next to another hard session — a
    warning on the day, never a refusal."""
    this_week = cp.monday_of(day) == cp.monday_of(today)
    target = day != moving.day and (day >= today or (day in free and this_week))
    return target, bool(target and moving.kind in cp.HARD and any(day + timedelta(days=k) in hard for k in (-1, 1)))


def drops(row, shown: list[date], live: list, today: date, free: frozenset) -> dict:
    """What the calendar needs to let a session be picked up and dropped on a day by hand (coaching-calendar.js):
    the days shown that take it, those of them that would put two hard days side by side — the same answers as
    « Déplacer » (`drop`) — and the words its block carries while it is held."""
    hard = hard_days(live, row)
    said = [(day, *drop(day, row, today, free, hard)) for day in shown]
    return {"to": " ".join(d.isoformat() for d, ok, _ in said if ok),
            "warn": " ".join(d.isoformat() for d, _, warn in said if warn),
            "what": f"{short_title(row.kind, row.structure)} {hm(row.minutes)}"}


def bounds(state: co.State) -> tuple[date, date]:
    """The first and last Mondays the calendar shows."""
    days = [r.day for r in state.rows if r.status != co.CANCELLED]
    m0 = cp.monday_of(state.clock.today)
    first = min([state.plan.start_monday, m0] + [cp.monday_of(d) for d in days])
    last = max([m0] + [cp.monday_of(d) for d in days])
    return first, last


def week_summary(state: co.State, monday: date, done: dict[date, float]) -> dict:
    """The week's one bar: « fait / prévu » in time; a week still to come says its planned time alone (`short`: the
    next week's row, « 5h30 »)."""
    planned = sum(r.minutes for r in state.rows if cp.monday_of(r.day) == monday and r.status != co.CANCELLED
                  and r.kind != cp.RACE)
    did = done.get(monday, 0)
    if monday > cp.monday_of(state.clock.today):
        return {"planned": planned, "done": 0, "fill": 0, "label": f"{hm(planned)} prévues" if planned else "",
                "line": f"{hm(planned)} prévues" if planned else "", "short": hm(planned) if planned else "",
                "aria": f"{hm_long(planned)} prévues"}
    fill = round(min(1.0, did / planned), 3) if planned else (1.0 if did else 0)
    return {"planned": planned, "done": did, "fill": fill,
            "label": f"{hm(did)} / {hm(planned)}" if planned else (hm(did) if did else ""),
            "line": f"{hm(did)} sur {hm(planned)}" if planned else (f"{hm(did)} faites" if did else ""),
            "short": f"{hm(did)} sur {hm(planned)}" if planned else (f"{hm(did)} faites" if did else ""),
            "aria": f"{hm_long(did)} faites sur {hm_long(planned)} prévues" if planned else
            (f"{hm_long(did)} faites, rien de prévu" if did else "Rien de prévu")}


def week_note(state: co.State, monday: date, coach: bool = False) -> dict:
    """The week's phase, the one line an adaptation gives it (a week the form lightened says why to the athlete
    only), and — a plan with a fixed session — the race week's line."""
    entry = (state.plan.adaptations or {}).get(monday.isoformat()) or {}
    phase = cp.phase_of(monday, state.inputs) if monday >= state.plan.start_monday else None
    reason = entry.get("reason") or ""
    rd = state.goal.race_day
    return {"phase": cp.PHASES.get(phase) if phase and phase != "apres" else None,
            "reason": COACH_WEEK if coach and reason == cp.FORM else cp.REASONS.get(reason),
            "fixed": rp.fr(FIXED_RACE_WEEK) if state.inputs.fixed is not None and rd is not None
            and cp.monday_of(rd) == monday else None}


def _attach(run, live: list, today: date) -> dict | None:
    """A run outside the plan may be a session of the week done on another day: one missed earlier this week
    first, else one still planned; among them the closest duration — « C’est ma séance de mardi »."""
    week = cp.monday_of(run.day)
    if week != cp.monday_of(today):
        return None
    left = [r for r in live if co.movable(r, today) and r.day != run.day and cp.monday_of(r.day) == week
            and r.activity_id is None]
    if not left:
        return None
    row = min(left, key=lambda r: (r.status != co.MISSED, abs(r.minutes - run.minutes), r.day))
    return {"id": row.id, "day": run.day.isoformat(),
            "label": f"C’est ma séance de {JOURS_L[row.day.weekday()]}",
            "what": f"{cp.title(row.kind, row.structure)} {hm(row.minutes)}"}


def day_name(day: date, today: date) -> str:
    """The day's heading: « Aujourd’hui », else « Vendredi 27 » (within three weeks), else « Vendredi 27 décembre »."""
    if day == today:
        return "Aujourd’hui"
    name = f"{JOURS_L[day.weekday()].capitalize()} {day.day}"
    return name if abs((day - today).days) < 21 else f"{name} {MOIS_L[day.month - 1]}"


def day_word_title(day: date, today: date) -> str:
    """The ticket's title: « Aujourd’hui », « Hier », « Demain », else the weekday (« Samedi »)."""
    gap = (day - today).days
    return {0: "Aujourd’hui", -1: "Hier", 1: "Demain"}.get(gap) or JOURS_L[day.weekday()].capitalize()


FIRST_EMPTY = "Aucune séance à placer cette semaine-là."


def side_by_side(inp: cp.Inputs) -> bool:
    """Two days only, and they are neighbours (Sunday and Monday too): the plan writes no session with rhythm — a
    fixed session stays where the athlete put it (co.fixed_warning says it instead)."""
    days = cp.days_used(inp)
    return (inp.intent is not None and len(days) == 2 and cp.circular(*days) == 1 and not cp.novice(inp)
            and inp.fixed is None)


def short_race(inp: cp.Inputs, weeks: list) -> str | None:
    """A race closer than the long run can grow (one step of 5 min a loading week: the single-session rule): said at
    creation — « Ta course arrive vite : … »."""
    if inp.intent is None or inp.goal.race_day is None or not inp.goal.race_minutes:
        return None
    longest = max((s.minutes for w in weeks if w.phase not in ("affutage", "apres") for s in w.sessions
                   if s.kind == cp.LONG), default=0)
    race = int(round(inp.goal.race_minutes))
    if longest >= race - cp.STEP:
        return None
    if not longest:
        return f"Ta course arrive vite : pas de sortie longue avant elle, seulement l’affûtage ({hm(race)} de course)."
    return (f"Ta course arrive vite : ta plus longue sortie atteindra {hm(longest)}, moins que le temps de ta course "
            f"({hm(race)}).")


def profile_lines(inp: cp.Inputs, weeks: list | None = None) -> list[str]:
    """What the start screen says of these answers, only what they lead to that the athlete may want to change
    (the rules themselves are in « Comment ça marche »): the fixed session next to the long run; two days side by
    side (no session with rhythm); a race closer than the long run can grow."""
    lines = []
    if inp.fixed is not None:
        warning = co.fixed_warning(inp.fixed, inp.long_day)
        if warning:
            lines.append(rp.fr(warning) or warning)
    if side_by_side(inp):
        lines.append(rp.fr(SIDE_BY_SIDE) or SIDE_BY_SIDE)
    short = short_race(inp, weeks or [])
    if short:
        lines.append(rp.fr(short) or short)
    return lines


def peak_view(inp: cp.Inputs, weeks: list) -> dict:
    """« Semaines de pic » on the start screen: the choices (the plan's own peak first, « Auto »; then by
    PEAK_STEP, never under the starting volume) and the line that says where the weeks climb to and when — or that
    the peak chosen is out of reach before the race, the climb held to GROWTH a week. « Garder la forme » holds its
    volume: nothing is offered."""
    if cp.rule_set(inp) == cp.HOLD or not weeks:
        return {"peaks": [], "peak": None, "peak_line": None}
    auto = cp.ceiling_of(dataclasses.replace(inp, peak=None), inp.base)
    first = max(cp.PEAK_RANGE[0], math.ceil(inp.base / cp.PEAK_STEP) * cp.PEAK_STEP)
    values = sorted({*range(first, cp.PEAK_RANGE[1] + 1, cp.PEAK_STEP), *([inp.peak] if inp.peak else [])})
    peaks = [("", f"Auto{NBSP}· {hm(auto)}")] + [(str(m), hm(m)) for m in values]
    climb = [w for w in weeks if w.phase != "affutage" and w.minutes]  # what the sessions hold, not the target
    top = max((w.minutes for w in climb), default=0)
    race = inp.goal.race_day is not None
    whole = race and any(w.phase == "affutage" for w in weeks)  # the weeks written reach the race
    if inp.peak and whole and top < inp.peak - cp.STEP:
        line = (f"Ton pic de {hm(inp.peak)} ne sera pas atteint avant ta course : à +10{NBSP}% par semaine, "
                f"tu monteras jusqu’à {hm(top)}.")
    elif not whole and top < cp.ceiling_of(inp, inp.base) - cp.STEP:  # weeks not written yet: still climbing
        line = (f"Tes semaines monteront de {hm(inp.base)} vers {hm(cp.ceiling_of(inp, inp.base))}, "
                f"+10{NBSP}% par semaine.")
    elif top > inp.base:
        reached = next(w for w in climb if w.minutes == top)
        line = (f"Tes semaines monteront de {hm(inp.base)} à {hm(top)} (pic atteint la semaine du "
                f"{week_label(reached.monday)})" + (", puis baisseront avant ta course." if race else "."))
    else:
        line = f"Tes semaines resteront autour de {hm(inp.base)}."
    return {"peaks": peaks, "peak": str(inp.peak) if inp.peak else "", "peak_line": line}


# « Modifier le plan de <Prénom> » (owner, 21 Dec 2026): the start screen's lines are written to the athlete (« ta
# course », « tu monteras »); a follower who changes the plan reads them about the athlete. The verbs first (the
# few the screen's lines use, the name in place of « tu »), then the possessives (sa, ses, son: never a gender).
FOLLOWER_VERBS = (("Choisis ce que tu veux", "Choisis ce que veut {name}"), ("tu monteras", "ses semaines monteront"),
                  ("Tu cours", "{name} court"), ("tu cours", "{name} court"))
FOLLOWER_WORDS = re.compile(r"\b([Tt])(a|es|on)\b")


def about_athlete(text: str | None, name: str) -> str | None:
    """A line of the start screen, said to a follower about the athlete: « Choisis ta course » → « Choisis sa
    course », « tu monteras » → « ses semaines monteront »."""
    if not text:
        return text
    for said, about in FOLLOWER_VERBS:
        text = text.replace(said, about.format(name=name))
    return FOLLOWER_WORDS.sub(lambda m: ("S" if m.group(1) == "T" else "s") + m.group(2), text)


def first_week_about(pv: dict, name: str) -> dict:
    """The start screen's week (`first_week`, or the router's {"error"}) as a follower reads it: its lines about
    the athlete."""
    out = dict(pv)
    for key in ("error", "aria", "empty", "peak_line"):
        out[key] = about_athlete(out.get(key), name)
    out["lines"] = [about_athlete(line, name) for line in out.get("lines") or []]
    return out


def first_week(days: tuple[int, ...], long_day: int, base: int, goal: cp.Goal, today: date,
               intent: str | None = None, level: cp.Level | None = None, fixed: cp.Fixed | None = None,
               peak: int | None = None, sport: str = cp.RUN) -> dict:
    """The onboarding's preview: the first complete week of the plan these answers would make — this week on a
    Monday, the next one otherwise (the only week left before a race this week) — drawn day by day, and the first
    session to come. The sessions are the generator's own (coaching_plan.build, the call sync makes for a plan
    saved now, with the intent's rules); nothing is read or written."""
    inp = cp.Inputs(tuple(days), long_day, base, cp.monday_of(today), goal, {}, intent=intent,
                    level=level.level if level is not None and intent is not None else None, fixed=fixed, peak=peak,
                    sport=sport)
    weeks = cp.build(inp, today)
    ahead = [s for w in weeks for s in w.sessions if s.day >= today]
    week = weeks[0] if weeks and (today.weekday() == 0 or len(weeks) == 1) else weeks[1] if len(weeks) > 1 else None
    monday = week.monday if week else cp.monday_of(today) + timedelta(weeks=0 if today.weekday() == 0 else 1)
    shown = [s for s in week.sessions if s.day >= today] if week else []
    scale = max([BAR_SCALE_MIN] + [s.minutes for s in shown if s.kind != cp.RACE])
    cols, said, kinds = [], [], []
    for i in range(7):
        day = monday + timedelta(days=i)
        bars = []
        for s in shown:
            if s.day != day:
                continue
            cls = KIND_CLASS.get(s.kind, "easy")
            bars.append({"cls": cls, "h": 100 if s.kind == cp.RACE else bar_height(s.minutes, scale),
                         "duration": "" if s.kind == cp.RACE else hm(s.minutes).replace(" min", NNBSP + "min")})
            name = cp.title(s.kind, s.structure)
            said.append(f"{JOURS_L[i]} : {name if cp.is_fixed(s.structure) else name.lower()}"
                        + ("" if s.kind == cp.RACE else f" {hm_long(s.minutes)}"))
            if cls not in kinds:
                kinds.append(cls)
        cols.append({"wd": JOURS[i], "bars": bars})
    first = ahead[0] if ahead else None
    if first is not None:
        when = ("aujourd’hui" if first.day == today else "demain" if first.day == today + timedelta(days=1)
                else viz.d_long(first.day))
        what = session_name(first) + ("" if first.kind == cp.RACE else f" {hm(first.minutes)}")
    total = sum(s.minutes for s in shown if s.kind != cp.RACE)
    return {"label": week_label(monday), "cols": cols, "empty": FIRST_EMPTY if not shown else None,
            "legend": [(cls, word) for cls, word in (LEGEND_BIKE if sport == cp.BIKE else LEGEND) if cls in kinds],
            "aria": f"Semaine du {week_label(monday)}, {len(shown)} séance{'s' if len(shown) > 1 else ''}"
                    + (f", {hm_long(total)}" if total else "") + (" : " + " ; ".join(said) if said else "") + ".",
            "first": {"when": when, "what": what} if first is not None else None,
            "lines": profile_lines(inp, weeks), **peak_view(inp, weeks)}


def header(state: co.State, coach: bool = False) -> dict:
    """The road's one line — the countdown, the race, the time the plan runs on (once) —, the phase (the followed
    athletes' list), and the line of a lost race (the only alert the road carries)."""
    today = state.clock.today
    monday = cp.monday_of(today)
    # a plan that lost its race starts again next Monday: this week keeps no phase
    phase = cp.phase_of(monday, state.inputs) if monday >= state.plan.start_monday else "apres"
    lead, race = road_head(state.goal, today, state.inputs.intent)
    return {"goal": countdown(state.goal, today, state.inputs.intent), "lead": lead, "race": race,
            "time": goal_time(state.goal, coach),
            "phase": cp.PHASES.get(phase) if phase != "apres" else None, "ended": ended_line(state)}
