"""« Modifier mon plan » › « Comment mon plan est écrit » (docs/coaching.md): the athlete's own plan first (its phases, its volume),
three figures to remember, then the rules by question, folded, a few short lines each. Owner, 23 Dec 2026: the former
list of some twenty paragraphs was « pas dingue en termes d'UX ». Only the rules of this plan are said: its intent, its
level, its sport, its number of days — never the four cases one after the other."""
from __future__ import annotations

from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_screen as cs
from app.services import coaching_view as cv
from app.services import plan_ai
from app.services import race_prep as rp
from app.services import strength
from app.services.viz import JOURS, JOURS_L

INTENT_LINES = {
    cp.HOLD: "Garder la forme : le même volume chaque semaine, 75 minutes au moins, sans semaine allégée.",
    cp.ONE: "Il part de ton volume habituel et monte d’environ 10 % par semaine. Une semaine sur quatre est plus "
            "légère.",
}
INTENT_LINES[cp.TODAY] = INTENT_LINES[cp.BEFORE] = INTENT_LINES[cp.ONE]
IN_TIME = "Il est en temps, pas en kilomètres."
LEVEL_READ = "Ton niveau est lu sur tes 12 dernières semaines, jamais demandé."
BEGINNER = "Tu débutes : huit semaines en aisance d’abord, puis une séance intense courte par semaine et quatre jours au plus."
WEEK = ("Une sortie longue et du facile, avec une séance plus soutenue dès deux séances par semaine.",
        "Aucune séance de moins de 30 minutes, et seulement tes jours disponibles.")
GYM = ("Du renforcement, 20 à 30 minutes : deux fois par semaine, puis une à l’approche de ta course. Jamais la veille "
       "d’une séance intense.")
HOLD_WEEK = "Ta sortie longue ne dépasse pas 1 h 30."
PACES = ("L’allure vient de tes meilleurs efforts du 400 m au 5 km des 16 dernières semaines, le cardio de ta FC max.",
         "Les allures valent sur le plat. « max » sur un footing : pas plus vite que cette allure.",
         "Sur les efforts de moins de 3 minutes, suis ta sensation : le cardio n’a pas le temps de monter.",
         "Pas assez de sorties : rien n’est affiché, et la sensation reste le repère.")
WATTS = "Avec ta FTP, les efforts ont une cible en watts."
CHANGES = ("Il se relit chaque nuit et à chaque ouverture. Ce que tu as fait, modifié ou déplacé, il n’y touche jamais.",
           "Une sortie imprévue : il lit si elle était intense ou tranquille, et réorganise la semaine. Il l’a crue "
           "intense ? Un ressenti « Facile » la rend tranquille.",
           "Le facile te paraît dur, ou des séances sautent : la semaine suivante s’allège.")
FORM = ("« Adapter à ma forme », si tu l’actives : après une nuit de récupération basse (VFC, sommeil, FC de nuit), ta "
        "séance intense devient un footing et se décale.")
RACE = ("Il vise ton objectif, sinon l’estimation de la page de ta course.",
        "Deux semaines d’affûtage avant : le volume baisse, quelques efforts courts restent.")
RACE_TRAIL = "En trail, tes sorties longues visent aussi un dénivelé, qui monte au fil des semaines."
AROUND = ("Ajoute ta séance de club dans Coaching, coche « Chaque mercredi » et donne-lui un nom : il garde ce jour et "
          "écrit le reste autour. Sans nom, il écrit la séance. "
          "Deux par semaine au plus.",
          "Une séance intense que tu fais déjà le même jour la plupart des semaines : il la garde tout seul.",
          "Un événement où tu as répondu « Je viens » compte comme ta séance du jour.",
          "Une course datée avant ton objectif : le plan s’allège avant et récupère après.",
          "Agenda relié : chaque séance prend un créneau libre, et un jour plein décale la sienne.")
RIDE = "Une sortie à vélo ajoutée se coche toute seule, sans compter dans tes semaines de course."


def _fr(text: str) -> str:
    """French spacing: no line starts with « : » or « ? »."""
    return (rp.fr(text) or text).replace(" ?", "\u00a0?").replace("« ", "«\u00a0").replace(" »", "\u00a0»")


def _phases(state: co.State) -> list[dict]:
    """The plan's phases in their order: the word, its colour's class, its dates, whether today is in it."""
    strip = cs.strip(state, set())
    return strip["legend"] if strip else []


def _facts(state: co.State) -> list[tuple[str, str]]:
    two = cp.rule_set(state.inputs) in (cp.TODAY, cp.BEFORE)
    return [("80 %", "de la semaine au moins en aisance"),
            ("2 max" if two else "1 max", "séances intenses par semaine, jamais deux jours de suite" if two
             else "séance intense par semaine, jamais à côté d’un autre jour dur"),
            ("+10 % max", "par sortie, comparé à la plus longue des 30 derniers jours")]


def availability(state: co.State) -> dict:
    """« Modifier mon plan » › « Mes disponibilités » (owner, 24 Dec 2026): the days to run, the long run's and the time a weekday
    leaves, as the plan has them, each with its choices. « Garder la forme » holds its volume: no weekday limit."""
    plan, held = state.plan, cp.rule_set(state.inputs) == cp.HOLD
    return {"days": [(d, JOURS[d], JOURS_L[d], d in plan.weekdays) for d in range(7)], "long": plan.long_day,
            "weekdays": [] if held else cv.weekday_options(state.inputs),
            "weekday": str(plan.weekday_minutes or "")}


def method(state: co.State, *, ai: bool, shared: bool) -> dict:
    """What the row draws. `ai`: the adjustment by an AI exists for this athlete; `shared`: they show their heart rate
    and recovery to someone (« ne voit jamais pourquoi » is no longer true for everyone)."""
    inp, bike = state.inputs, state.plan.sport == cp.BIKE
    rules = cp.rule_set(inp)
    volume = [INTENT_LINES[rules], IN_TIME, LEVEL_READ] + ([BEGINNER] if inp.level == cp.DEBUTANT else [])
    week = list(WEEK) + ([HOLD_WEEK] if rules == cp.HOLD and not bike else [])
    if len(cp.days_used(inp)) == 2 and not bike:
        week = [*cv.TWO_DAYS, cv.SIDE_BY_SIDE, WEEK[1]]
    if not strength.is_off(state.plan):
        week.append(GYM)
    changes = [*CHANGES, FORM] + ([plan_ai.METHOD_LINE] if ai else []) + [cv.SHARED_WHY if shared else cv.NEVER_WHY]
    topics = [("Comment monte le volume ?", volume), ("Que contient une semaine ?", week),
              ("D’où viennent les cibles ?", [WATTS] if bike else list(PACES)),
              ("Quand change-t-il tout seul ?", changes)]
    if state.goal.race_day is not None:
        topics.append(("Comment prépare-t-il ta course ?", [*RACE] + ([RACE_TRAIL] if state.goal.trail and not bike else [])))
    topics.append(("Et mon club, mes rendez-vous ?", [*AROUND] + ([] if bike else [RIDE])))
    return {"phases": _phases(state), "volume": cs.volume_line(state), "facts": [(_fr(a), b) for a, b in _facts(state)],
            "topics": [(_fr(title), [_fr(line) for line in lines]) for title, lines in topics]}
