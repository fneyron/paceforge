"""« Renforcement » in the plan (owner, 24 Dec 2026: « ajoute alors le renforcement »; docs/coaching.md › « Le
renforcement »): one or two short sessions a week, written beside the runs and never counted in them.

Two a week while the plan builds, one from the specific phase on, none in the last days before a race:
- heavy loads and plyometrics improve running economy (Llanos-Lagos 2024), two to three times a week (Blagrove 2018),
  also at the end of a long run (Zanini 2025); once a week then keeps it (Beattie 2017; Rønnestad 2010);
- the legs run worse for a day after it (Doma 2015): never the day before a hard session, 48 h between two.

Where it is done is the athlete's one choice (owner, 26 Dec 2026: « Comme tu le sens », then « il faut que ce soit
utile pour tous les sports »): at home (a bag, two weights) or in a gym, where the squat takes a bar. The loads rise by
themselves with the sessions done (`stage_of`): two sets to start, three, then heavy — the gains in running economy are
shown for loads of 80 % of the maximum and more, alone or with jumps, not for moderate ones (Llanos-Lagos 2024); heavy
strength also helps cyclists (Rønnestad 2010, 2015), without jumps. A trail race adds a slow step-down for the descents:
running downhill is what prepares for them best (Bontemps 2020); the exercise itself is a practical choice (H).

Nothing is stored but what the athlete said (coaching_plans.fixed › « strength »: the days ticked, the days put off,
turned off, « en salle »): the days are worked out from the plan's runs at each reading, so a session not done simply goes to the
week's next good day. A session recorded by a watch ticks itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from itertools import combinations
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.models.activity import Activity
from app.services import coaching_plan as cp
from app.services import muscles

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

SPORTS = ("WeightTraining", "Crossfit", "Workout")  # recorded, these are a strength session
MIN_MINUTES = 10  # choix pratique: a shorter recording is a false start
BUILD, KEEP = 2, 1  # sessions a week (Blagrove 2018; Beattie 2017)
APART = 2  # days between two: 48 h (Beattie 2017 and most trials Blagrove 2018 reviews)
CLEAR = 10  # (H) days before a race without any
EASE = 14  # (H) days after a pause of more than cp.PAUSE_SHORT days with one a week
FIRST = 4  # (H) the first sessions: two sets, no jumps (muscle damage falls from the second one on: Doma 2015)
KEPT = 400  # choix pratique: how long a tick is kept, in days
HEAVY = 12  # (H) from this session on, the heavy stage: six weeks at two a week (Beattie 2017 builds up over weeks)
MINUTES = {True: 20, False: 30}  # (H) a session of two sets, of three
GYM_MINUTES = 40  # (H) in a gym from three sets on: three minutes of rest between heavy sets
KEY = "strength"
PLANNED, DONE, OPEN = "planned", "done", "missed"  # OPEN: behind, this week, not ticked

SQUAT: dict[str, Any] = dict(
    figure="split", name="Fente sur place", reps="8 par jambe",
    steps=("Un pied loin devant l’autre, un poids dans chaque main ou un sac à dos chargé.",
           "Descends tout droit jusqu’à ce que le genou arrière frôle le sol.",
           "Remonte en poussant dans le pied avant."),
    why="Squats et fentes lourds sont au cœur des programmes testés chez des coureurs (Blagrove 2018).")
BAR: dict[str, Any] = dict(
    figure="squat", name="Squat avec barre", reps="5",
    steps=("La barre posée sur le haut du dos, les pieds à la largeur des épaules.",
           "Descends les fesses en arrière, le dos droit, jusqu’à ce que les cuisses soient à l’horizontale.",
           "Remonte en poussant fort dans le sol."),
    why="Les charges lourdes, 80 % du maximum et plus, sont celles qui rendent la foulée plus économe "
        "(Llanos-Lagos 2024) ; le squat lourd aide aussi les cyclistes (Rønnestad 2015).")
DOWN: dict[str, Any] = dict(
    figure="stepdown", name="Descente de marche lente", reps="6 par jambe",
    steps=("Debout sur une marche, sur une jambe, l’autre pied dans le vide devant toi.",
           "Plie la jambe d’appui en trois secondes, jusqu’à ce que l’autre talon touche le sol.",
           "Remonte en poussant dans la jambe d’appui."),
    why="Pour les descentes de ta course : la cuisse freine en s’allongeant, comme ici. Ce qui y prépare le mieux "
        "reste de courir en descente à l’entraînement (Bontemps 2020).")
REPS = {"hop": "5 par jambe", "hinge": "8 par jambe", "calf": "10 par jambe", "nordic": "4",
        "side": "5 fois 10 s, chaque côté", "back": "5 fois 10 s, chaque côté"}
# the heavy stage: fewer repetitions under a heavier load, for the three loaded exercises
HEAVY_REPS = {"squat": "6 par jambe", "hinge": "6 par jambe", "calf": "8 par jambe"}
BASE = ("hop", "squat", "hinge", "calf")  # the jumps first, while the legs are fresh
LOADED = ("squat", "hinge", "calf")
LOAD = "Prends un poids qui te laisse une ou deux répétitions en réserve. 2 minutes de repos entre les séries."
LOAD_HEAVY = ("Plus lourd qu’au début : un poids que tu ne pourrais pas soulever plus de 7 ou 8 fois. "
              "3 minutes de repos entre les séries.")
CARE = "Arrête en cas de douleur."
STAGES = ("2 séries", "3 séries", "3 séries, lourd")  # what the plan writes as the sessions add up


@dataclass(frozen=True)
class Day:
    day: date
    status: str
    minutes: int
    light: bool = False
    recorded: bool = False  # done from an activity: nothing to untick
    stage: int = 0  # 0: the first sessions, 1: three sets, 2: heavy (stage_of)


# ── what the athlete said ───────────────────────────────────────────────────

def said(plan) -> dict:
    kept = (getattr(plan, "fixed", None) or {}).get(KEY)
    return kept if isinstance(kept, dict) else {}


def is_off(plan) -> bool:
    return bool(said(plan).get("off"))


def _dates(plan, name: str) -> set[date]:
    out = set()
    for value in said(plan).get(name) or []:
        try:
            out.add(date.fromisoformat(str(value)))
        except ValueError:
            continue
    return out


def _write(plan, state: dict) -> None:
    rest = {k: v for k, v in (plan.fixed or {}).items() if k != KEY}
    state = {k: v for k, v in state.items() if v}
    plan.fixed = {**rest, KEY: state} if state else (rest or None)


def turn(plan, on: bool) -> None:
    _write(plan, {**said(plan), "off": not on})


def in_gym(plan) -> bool:
    """« En salle »: the athlete has a bar and plates (their one choice; at home by default)."""
    return bool(said(plan).get("gym"))


def place(plan, gym: bool) -> None:
    _write(plan, {**said(plan), "gym": gym})


def stage_of(n_done: int) -> int:
    """The plan's own progression, from the sessions already done: 0 under FIRST, 2 from HEAVY on."""
    return 0 if n_done < FIRST else 1 if n_done < HEAVY else 2


def minutes_of(stage: int, gym: bool) -> int:
    return MINUTES[True] if stage == 0 else GYM_MINUTES if gym else MINUTES[False]


def tick(plan, day: date, value: str, today: date) -> None:
    """« C’est fait » (`done`), taken back (`undo`), or « Pas ce jour-là » (`skip`: the week's next good day)."""
    done, skip = _dates(plan, "done"), _dates(plan, "skip")
    done.discard(day)
    skip.discard(day)
    if value == "done":
        done.add(day)
    elif value == "skip":
        skip.add(day)
    since = today - timedelta(days=KEPT)
    _write(plan, {**said(plan), "done": sorted(d.isoformat() for d in done if d >= since),
                  "skip": sorted(d.isoformat() for d in skip if d >= cp.monday_of(today))})


# ── the days ────────────────────────────────────────────────────────────────

async def recorded(db: AsyncSession, user_id: int, today: date, zone) -> dict[date, int]:
    """{day: minutes} of the strength sessions a watch or an app recorded."""
    since = datetime.combine(today - timedelta(days=KEPT), time.min, tzinfo=timezone.utc)
    out: dict[date, int] = {}
    for start, seconds in (await db.execute(
            select(Activity.start_date, Activity.elapsed_time)
            .where(Activity.user_id == user_id, Activity.start_date >= since, Activity.sport_type.in_(SPORTS)))).all():
        minutes = round((seconds or 0) / 60)
        if minutes < MIN_MINUTES:
            continue
        start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
        day = start.astimezone(zone).date()
        out[day] = max(out.get(day, 0), minutes)
    return out


def per_week(monday: date, inp: cp.Inputs) -> int:
    phase = cp.phase_of(monday, inp)
    if phase == "apres":
        return 0
    for first, last in inp.pauses:
        if cp.eases_back(first, last) and first <= monday + timedelta(days=6) and monday <= last + timedelta(days=EASE):
            return KEEP
    return KEEP if phase in ("specifique", "affutage") else BUILD


def _cost(day: date, kinds: dict[date, set[str]]) -> int:
    """An easy day first; a quality day is right too (hard days stay hard, the easy ones easy: choix pratique)."""
    today = kinds.get(day, set())
    return 3 if not today else 1 if today & {cp.QUALITY, cp.HILLS} else 0


def _choose(days: list[date], n: int, held: set[date], kinds: dict[date, set[str]]) -> list[date]:
    """The n days (fewer when the week has no room) that cost least, APART from each other and from `held`."""
    free = [d for d in days if all(abs((d - h).days) >= APART for h in held)]
    for k in range(min(n, len(free)), 0, -1):
        fits = [c for c in combinations(free, k) if all((b - a).days >= APART for a, b in zip(c, c[1:]))]
        if fits:
            return list(min(fits, key=lambda c: (sum(_cost(d, kinds) for d in c), c)))
    return []


def days_of(plan, rows: list, inp: cp.Inputs, today: date, gym: dict[date, int] | None = None,
            away: frozenset[date] = frozenset()) -> dict[date, Day]:
    """Every strength session to show. `rows`: the plan's sessions; `gym`: `recorded`; `away`: the days the athlete
    cannot train (unavailable, paused, a low morning)."""
    gym = gym or {}
    ticked = _dates(plan, "done")
    done = {d for d in ticked | set(gym) if d <= today}
    out = {d: Day(d, DONE, gym.get(d) or MINUTES[False], recorded=d in gym) for d in done}
    if is_off(plan):
        return out
    live = [r for r in rows if r.status != "cancelled"]
    kinds: dict[date, set[str]] = {}
    for r in live:
        kinds.setdefault(r.day, set()).add(r.kind)
    skip = _dates(plan, "skip") | away
    race = inp.goal.race_day
    for r in live:  # a race on the way: none on its light days (coaching_around.ease_days)
        around = (getattr(r, "structure", None) or {}).get("autour")
        if around:
            skip |= {r.day + timedelta(days=k) for k in range(-around[0], around[1] + 1)}
    last = max(kinds, default=today)
    taken, n_done, gym_place = set(done), len(done), in_gym(plan)

    def good(d: date) -> bool:
        here = kinds.get(d, set())
        return (d not in skip and (bool(here) or d.weekday() in inp.days) and not here & {cp.LONG, cp.RACE}
                and not kinds.get(d + timedelta(days=1), set()) & cp.HARD
                and not (race and race - timedelta(days=CLEAR) <= d <= race + timedelta(days=CLEAR)))

    monday = first = cp.monday_of(today)
    while monday <= last:
        week = [monday + timedelta(days=i) for i in range(7) if monday + timedelta(days=i) >= inp.start_monday]
        n = per_week(monday, inp)
        mine = {d for d in done if d in week}
        if monday == first:  # what was meant before today and not ticked: still there to tick
            meant = _choose([d for d in week if good(d) and d not in done], n - len(mine), taken, kinds)
            for d in meant:
                if d < today and done:  # who never did one is reproached nothing
                    stage = stage_of(n_done)
                    out[d] = Day(d, OPEN, minutes_of(stage, gym_place), stage == 0, stage=stage)
        for d in _choose([d for d in week if d >= today and good(d) and d not in done], n - len(mine), taken, kinds):
            stage = stage_of(n_done)
            out[d] = Day(d, PLANNED, minutes_of(stage, gym_place), stage == 0, stage=stage)
            taken.add(d)
            n_done += 1
        monday += timedelta(weeks=1)
    return out


def of_state(state) -> dict[date, Day]:
    """The days for a plan in sync (coaching.State)."""
    from app.services import coaching as co

    off = co.off_days(state.plan) | co.pause_days(state.plan) | frozenset(state.low)
    if state.agenda is not None:
        off |= frozenset(state.agenda.away)
    return days_of(state.plan, state.rows, state.inputs, state.clock.today, getattr(state, "gym", None), off)


# ── what it holds ───────────────────────────────────────────────────────────

def session(light: bool, bike: bool = False, weak: list[dict] | None = None, *, stage: int | None = None,
            gym: bool = False, downhill: bool = False) -> list[dict]:
    """The exercises, in order. `weak`: muscles.exercises of the athlete's last test — a weak point the session
    already works is marked, the first of the others is added (one: the session stays short). `stage`: stage_of (by
    default 0 for a light session, else 1); `gym`: the squat with a bar; `downhill`: a trail race ahead, the slow
    step-down is added (then no other exercise for a weak point: five at most)."""
    stage = (0 if light else 1) if stage is None else stage
    light = stage == 0
    keys = [k for k in BASE if not (k == "hop" and (light or bike))]
    if downhill and not bike:
        keys.append("down")
    weak_keys = [e["key"] for e in weak or []]
    more = next((k for k in weak_keys if k not in keys and not (k == "hop" and light)), None)
    if more and len(keys) < 5:
        keys.append(more)
    sets, out = (2 if light else 3), []
    for k in keys:
        bar = k == "squat" and gym
        e = BAR if bar else SQUAT if k == "squat" else DOWN if k == "down" else muscles.EXERCISES[k]
        n = min(sets, 2) if k in ("nordic", "down") else sets
        reps = e["reps"] if k in ("squat", "down") else REPS[k]
        if stage == 2 and k in LOADED and not bar:
            reps = HEAVY_REPS[k]
        if bar and stage == 0:
            reps = "8"  # the movement first, under a light bar
        out.append(dict(key=k, figure=e["figure"], name=e["name"], dose=f"{n} × {reps}", steps=e["steps"],
                        why=e["why"], weak=k in weak_keys, heavy=stage == 2 and k in LOADED))
    return out


def progress(stage: int) -> dict:
    """Where the athlete is in the plan's progression: {n, of, word} — « 3 séries, lourd », step 3 of 3."""
    return {"n": stage + 1, "of": len(STAGES), "word": STAGES[stage]}


def load_line(stage: int) -> str:
    return LOAD_HEAVY if stage == 2 else LOAD


def words(day: Day) -> str:
    """« Renforcement 30 min »: the feed and the morning's notification."""
    return f"Renforcement {day.minutes} min"
