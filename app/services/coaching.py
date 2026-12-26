"""Coaching (beta, docs/coaching.md): the plan in the database. The rules are coaching_plan's (pure); this module
reads the athlete's day and runs, stores the plan, matches its sessions with the recorded activities, re-reads the
adaptation and rewrites what a regeneration may rewrite. The rules only: the AI adjustment, for an athlete who turned
it on, is services/plan_ai's, queued from here and run elsewhere.

`sync` is the one entry: called when a coaching page is rendered, after every change (a ressenti, a status, an
edit) and once a day for every plan (app.tasks.coaching). Nothing hooks into the provider syncs: a new activity is
matched the next time the plan is read (the page, the coach's page) or at the daily round at the latest.
"""
import hashlib
import json
import logging
import secrets
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from types import SimpleNamespace
from typing import Any

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app import features
from app.crypto import decrypt_secret, encrypt_secret
from app.models.coaching import CoachingInvite, CoachingLink, CoachingPlan, CoachingSession
from app.models.route import Route
from app.models.user import User
from app.services import coaching_agenda as ag
from app.services import coaching_plan as cp
from app.services import coaching_slots as cs
from app.services import health_consent
from app.services import plain_race as pr
from app.services import race_prep as rp
from app.services import sante_training as st
from app.services.race_plan import TARGET_VERSION
from app.services.viz import JOURS_L

logger = logging.getLogger(__name__)

INVITE_DAYS = 7  # a coach's code lives 7 days
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: read aloud or typed from a phone
CODE_LENGTH = 8
NOTE_MAX = 280
MINUTES_RANGE = (10, 600)  # what a typed duration is held to
MATCH_DAYS = 365  # sessions older than a year are no longer read against the activities
FIT = 0.2  # choix pratique: a run within 20 % of the planned duration is the session; beyond, « Fait autrement »
PLANNED, DONE, MISSED, CANCELLED = "planned", "done", "missed", "cancelled"


def is_run(s: st.Session) -> bool:
    """The activities the plan counts: the run family of sante_training.load_family (road, trail, treadmill)."""
    return st.load_family(s.sport) == "run"


def is_ride(s: st.Session) -> bool:
    """The activities a cycling plan counts (docs/coaching.md › « Le vélo »): the bike family of
    sante_training.load_family (road, gravel, mountain, e-bike, home trainer)."""
    return st.load_family(s.sport) == "bike"


def plan_sport(plan: CoachingPlan | None) -> str:
    """The sport the plan trains: coaching_plan.BIKE for a cycling plan, else RUN (every plan made before)."""
    return cp.BIKE if getattr(plan, "sport", None) == cp.BIKE else cp.RUN


def row_sport(row, plan: CoachingPlan | None) -> str:
    """A session's sport: the one its structure says (a ride added to a running plan), else its plan's."""
    return cp.sport_of(row.structure, plan_sport(plan))


def clean_sport(value) -> str:
    value = str(value or "").strip()
    return value if value in cp.SPORTS else cp.RUN


@dataclass
class Clock:
    now: datetime
    zone: tzinfo
    today: date


async def clock(db: AsyncSession, user: User, now: datetime | None = None) -> Clock:
    """The athlete's « now », clock and day, as Activités and Santé read them."""
    now = now or datetime.now(timezone.utc)
    zone = await st.athlete_clock(db, user.id, user)
    today = await st.athlete_today(db, user.id, now, zone=zone)
    return Clock(now, zone, today)


async def runs_of(db: AsyncSession, user_id: int, c: Clock, sport: str = cp.RUN) -> list[st.Session]:
    """The athlete's activities of `sport`: their runs, or their rides for a cycling plan (an outing recorded in
    pieces as one: `outings`)."""
    keep = is_ride if sport == cp.BIKE else is_run
    return outings([s for s in await st.load_sessions(db, user_id, c.today, zone=c.zone) if keep(s)])


async def activities_of(db: AsyncSession, user_id: int, c: Clock) -> dict[str, list[st.Session]]:
    """{sport: its activities}, the runs and the rides, from one reading (an outing recorded in pieces as one)."""
    every = await st.load_sessions(db, user_id, c.today, zone=c.zone)
    return {cp.RUN: outings([s for s in every if is_run(s)]), cp.BIKE: outings([s for s in every if is_ride(s)])}


# ── an outing recorded in pieces ────────────────────────────────────────────
# Owner, 21 Dec 2026: a 27-min run then, 2 min later, an 8-min fast one (the watch stopped between the two) made two
# sessions — the 8 min read as « Séance dure 8 min » — and two « C'était comment ? »; asked whether the pieces of one
# outing should be one session: « oui ». Same sport, the next piece starting at most OUTING_GAP after the previous one
# ended, the same day: one outing for Coaching (one session, one ressenti, its minutes, distance and climb added up).
# The activities stay apart everywhere else (Activités, Santé). A race is never joined. OUTING_GAP: choix pratique,
# no study (a stop for a drink, a change of shoes, a watch restarted; two outings of a day are hours apart).
OUTING_GAP = timedelta(minutes=30)


def _end(s: st.Session) -> datetime:
    return s.start + timedelta(minutes=float(s.elapsed or s.minutes or 0))


def _joins(a: st.Session, b: st.Session) -> bool:
    if a.day != b.day or a.is_race or b.is_race:
        return False
    gap = b.start - _end(a)
    return -timedelta(minutes=1) <= gap <= OUTING_GAP


def _joined(a: st.Session, b: st.Session) -> st.Session:
    """`a` and the piece after it as one outing: `a`'s id (stable as the pieces arrive), the times, distances and
    climbs added up, the heart rate averaged over the time."""
    minutes = float(a.minutes) + float(b.minutes)
    km = float(a.km or 0) + float(b.km or 0)
    hr: float | None = (a.hr * a.minutes + b.hr * b.minutes) / minutes if a.hr and b.hr and minutes else a.hr or b.hr
    peaks = [p for p in (a.hr_peak, b.hr_peak) if p]
    return replace(a, minutes=minutes, km=km, dplus=float(a.dplus or 0) + float(b.dplus or 0),
                   speed=km * 1000 / (minutes * 60) if km and minutes else None, hr=hr,
                   hr_peak=max(peaks) if peaks else None,
                   elapsed=(_end(b) - a.start).total_seconds() / 60, segs=None, splits=None,
                   indoor=a.indoor and b.indoor, located=a.located or b.located,
                   pieces=(a.pieces or (a.id,)) + (b.pieces or (b.id,)))


def outings(sessions: list[st.Session]) -> list[st.Session]:
    """One sport's activities with the pieces of an outing joined (see OUTING_GAP), in the order they came."""
    out: list[st.Session] = []
    for s in sorted(sessions, key=lambda s: s.start):
        if out and _joins(out[-1], s):
            out[-1] = _joined(out[-1], s)
        else:
            out.append(s)
    return out


def piece_ids(runs: list) -> list[int]:
    """Every activity behind these runs: their pieces too."""
    return sorted({i for run in runs for i in (getattr(run, "pieces", ()) or (run.id,))})


def joined_laps(laps: dict, runs: list) -> dict:
    """{run id: its laps} with an outing's pieces' laps one after the other under its id."""
    out = dict(laps)
    for run in runs:
        pieces = getattr(run, "pieces", ()) or ()
        if len(pieces) > 1:
            parts = [laps.get(i) for i in pieces]
            out[run.id] = [lap for part in parts if isinstance(part, list) for lap in part]
    return out


def weekly_minutes(runs: list[st.Session], today: date, n: int = cp.BASE_WEEKS) -> list[float]:
    """Running minutes of each of the last `n` complete weeks (Monday to Sunday on the athlete's clock), oldest
    first."""
    m0 = cp.monday_of(today)
    by: dict[date, float] = {}
    for s in runs:
        by[cp.monday_of(s.day)] = by.get(cp.monday_of(s.day), 0) + s.minutes
    return [by.get(m0 - timedelta(weeks=i), 0.0) for i in range(n, 0, -1)]


def done_by_week(runs: list[st.Session], rows: list[CoachingSession]) -> dict[date, float]:
    """{Monday: minutes done}: every run of the week, in the plan or not, and the sessions ticked « Fait » without a
    recorded activity; the race itself (its session and the activity matched to it) left out."""
    race_ids = {r.activity_id for r in rows if r.kind == cp.RACE and r.activity_id}
    out: dict[date, float] = {}
    for s in runs:
        if s.id not in race_ids:
            out[cp.monday_of(s.day)] = out.get(cp.monday_of(s.day), 0) + s.minutes
    for r in rows:
        if r.status == DONE and r.activity_id is None and r.kind != cp.RACE:
            out[cp.monday_of(r.day)] = out.get(cp.monday_of(r.day), 0) + (r.done_minutes or r.minutes)
    return out


# ── the goal ────────────────────────────────────────────────────────────────

async def goal_options(db: AsyncSession, user_id: int, today: date, sport: str | None = cp.RUN) -> list[Route]:
    """The athlete's races to come, by date: on foot for a running plan, by bike for a cycling one (only while
    cycling routes are shown at all: features.sport_hidden); `sport` None: both."""
    out = []
    for route in await rp.load_races(db, user_id, today):
        day = rp.race_day(route)
        kind = rp.sport(route)
        wanted = {"foot"} if sport == cp.RUN else {"bike"} if sport == cp.BIKE else {"foot", "bike"}
        if kind == "bike" and features.sport_hidden(getattr(route, "sport_type", None)):
            continue
        if day is not None and day >= today and kind in wanted:
            out.append(route)
    return out


def route_sport(route) -> str:
    """The plan's sport a Route is a race of: BIKE for a cycling race, else RUN."""
    return cp.BIKE if rp.sport(route) == "bike" else cp.RUN


def bike_expected_s(km: float | None, up: float | None = 0) -> int | None:
    """A cycling race's rough time without a time aimed at: BIKE_KMH on the flat and BIKE_CLIMB_H an hour per metre
    of climb (H, no study; the race's own page has a power model, coaching never guesses better than this)."""
    if not km or km <= 0:
        return None
    return int(round(3600 * (km / cp.BIKE_KMH + (up or 0) / cp.BIKE_CLIMB_H)))


OBJECTIVE, ESTIMATE, ROUGH = "objectif", "estimation", "approx"  # which time the plan runs on (Goal.time_kind)
PASSED, GONE = "passee", "supprimee"  # why a plan lost its race (CoachingPlan.goal_state["ended"])
# what the plan reads of its race: the light columns, and the row's last change (a save on the race page)
GOAL_COLUMNS = (*rp.RACE_COLUMNS, Route.updated_at)


def goal_of(route, objective_s: int | None = None, estimate_s: int | None = None) -> cp.Goal:
    """The race aimed at. Its expected time: the race page's objective (`objective_s`), else the simulator's own
    estimate for this athlete (`estimate_s`: both from routers.simulator.race_times, the page's reading), else — no
    prediction at all — the saved time or race_prep's rough guess from the distance and the D+. A trail race also
    gives its D+ per hour of race (the climb the long runs aim at)."""
    rd = rp.race_day(route)
    if route is None or rd is None:
        return cp.Goal()
    km, up = route.total_distance_km or 0, route.total_elevation_gain or 0
    bike = rp.sport(route) == "bike"  # a cycling race: no climb target, no pace (docs/coaching.md › « Le vélo »)
    trail = not bike and ((getattr(route, "sport_type", None) or "trail").lower() in ("trail", "ultra")
                          or up >= 10 * km > 0)
    if objective_s:
        seconds, kind = objective_s, OBJECTIVE
    elif estimate_s:
        seconds, kind = estimate_s, ESTIMATE
    else:
        seconds = (bike_expected_s(km, up) if bike and not getattr(route, "target_time_s", None) else
                   rp.expected_s(route)) or 3600
        kind = OBJECTIVE if getattr(route, "target_time_s", None) else ROUGH
    rate = up / (seconds / 3600) if trail and up > 0 else None
    return cp.Goal(rd, seconds / 60, trail, route.id, route.name or "", kind, rate, float(km) if km else None)


def new_race(user_id: int, fields: dict, sport: str, today: date) -> Route:
    """« Nouvelle course » as the athlete typed it: the same Route « Mes courses » makes (services/plain_race), so
    that a race is one thing in the whole site (owner, 25 Dec 2026). Not stored here: the preview only reads it,
    save_plan keeps it. Invalid says what is missing."""
    kind = pr.BIKE if sport == cp.BIKE else pr.TRAIL if fields.get("race_type") == pr.TRAIL else pr.ROAD
    try:
        values = pr.clean({"sport": kind, "name": fields.get("race_name"), "race_date": fields.get("race_date"),
                           "km": fields.get("race_km"), "climb": fields.get("race_climb")}, today)
        target = pr.clean_target(fields.get("race_h"), fields.get("race_min"))
    except pr.Invalid as e:
        raise Invalid(str(e)) from e
    # (« target_v »: an objective of the athlete's own, services/race_plan)
    return Route(user_id=user_id, target_time_s=target, params_json={"target_v": TARGET_VERSION} if target else None,
                 **values)


async def keep_race(db: AsyncSession, race: Route) -> int:
    """The id of the race just typed, stored in « Mes courses »; the one already there when the same form is sent
    twice (its name, day, sport and distance)."""
    same = (await db.execute(select(Route.id).where(
        Route.user_id == race.user_id, Route.name == race.name, Route.race_date == race.race_date,
        Route.sport_type == race.sport_type, Route.total_distance_km == race.total_distance_km,
        Route.target_time_s.is_not_distinct_from(race.target_time_s)).limit(1))).scalar_one_or_none()
    if same is not None:
        return same
    db.add(race)
    await db.flush()
    return race.id


async def plan_route(db: AsyncSession, plan: CoachingPlan):
    if not plan.route_id:
        return None
    return (await db.execute(select(Route).options(load_only(*GOAL_COLUMNS)).where(
        Route.id == plan.route_id, Route.user_id == plan.user_id))).scalar_one_or_none()


async def race_entry(db: AsyncSession, user: User, route) -> dict | None:
    """The race page's one line about Coaching, for a race on foot or by bike still to come: {href, label} — the plan that
    prepares it (« Plan de coaching · semaine 5 sur 12 »), else the way to make one with this race chosen. None
    without Coaching, for another sport, a race behind or undated, or on any failure (the race page never blanks)."""
    try:
        rd = rp.race_day(route)
        if not features.coaching_for(user) or rd is None or rp.sport(route) not in ("foot", "bike"):
            return None
        today = (await clock(db, user)).today
        if rd < today:
            return None
        plan = await get_plan(db, user.id)
        if plan is not None and plan.route_id == route.id:
            weeks = max(1, (cp.monday_of(rd) - plan.start_monday).days // 7 + 1)
            week = min(weeks, max(1, (cp.monday_of(today) - plan.start_monday).days // 7 + 1))
            return {"href": "/coaching", "label": f"Plan de coaching · semaine {week} sur {weeks}", "planned": True}
        if plan is not None:  # the plan prepares an earlier race: it goes on to this one after it (follow_goal)
            current = await plan_route(db, plan)
            first = rp.race_day(current) if current is not None else None
            if first is not None and today <= first < rd:
                nxt = await next_race(db, user.id, first, today)
                if nxt is not None and nxt.id == route.id:
                    name = getattr(current, "name", None) or "ta course"
                    return {"href": "/coaching", "label": f"Plan de coaching · enchaîne après {name}", "planned": True}
        return {"href": f"/coaching?refaire=1&course={route.id}", "label": "Préparer cette course avec Coaching"}
    except Exception:
        logger.exception("Coaching: the race page's line failed for route %s", getattr(route, "id", None))
        return None


def signature(route) -> str:
    """What a save on the race page moves: its date, objective, distance, D+, start, and the row's last change."""
    return "|".join(str(getattr(route, name, None)) for name in (
        "id", "race_date", "target_time_s", "total_distance_km", "total_elevation_gain", "start_hour", "start_minute",
        "updated_at"))


async def race_times(db: AsyncSession, plan: CoachingPlan, route, today: date) -> tuple[int | None, int | None]:
    """(objective, estimate) of the plan's race in seconds, as its page prints them (routers.simulator.race_times:
    the simulator's own prediction, never a second estimator). A prediction reads the whole course: it is kept on
    the plan for the day (`goal_state`) and read again when the race page saved something (`signature`) or the day
    changed (the athlete's level moves the estimate). A failure reads as « no prediction » for the day: the plan
    then runs on the saved time or the rough guess, the page never blanks."""
    sig, kept = signature(route), plan.goal_state or {}
    if kept.get("sig") == sig and kept.get("day") == today.isoformat():
        return kept.get("objective_s"), kept.get("estimate_s")
    times = None
    try:
        from app.routers import simulator

        times = await simulator.race_times(db, plan.user_id, route.id)  # reads only
    except Exception:
        logger.exception("Coaching: the race's prediction failed for user %d", plan.user_id)
    objective, estimate = times or (None, None)
    plan.goal_state = {"route": route.id, "sig": sig, "day": today.isoformat(), "objective_s": objective,
                       "estimate_s": estimate, **_history(kept, route, today, estimate)}
    return objective, estimate


HISTORY_WEEKS = 60  # choix pratique: a plan's horizon and some: one point a week, a few bytes each


def _history(kept: dict, route, today: date, estimate: int | None) -> dict:
    """The estimate week after week (docs/coaching.md › « La courbe du temps prévu »): {"history": [[day, seconds]…],
    "course"}, the last reading of each week. Another race, or a course of another length, starts it again."""
    course = f"{route.id}|{round(route.total_distance_km or 0, 1)}|{round(route.total_elevation_gain or 0)}"
    points = list(kept.get("history") or []) if kept.get("course") == course else []
    if estimate:
        monday = cp.monday_of(today).isoformat()
        points = [p for p in points if p[0] < monday] + [[today.isoformat(), int(estimate)]]
    return {"course": course, "history": points[-HISTORY_WEEKS:]} if points else {}


_PEEKED: dict[tuple, tuple[int | None, int | None]] = {}  # this worker's readings for the onboarding's preview
_PEEKED_MAX = 256


async def first_goal(db: AsyncSession, user: User, route_id: int | None, today: date,
                     sport: str = cp.RUN) -> cp.Goal:
    """The goal a plan made now would run on, for the onboarding's preview: the same race, the same times as sync
    reads (race_times), **without writing anything**. A prediction reads the whole course: the one the athlete's
    plan already kept for the day is taken, else it is computed once per worker, race and day (a chip tapped again
    costs nothing). Invalid for a race that is no longer the athlete's to choose."""
    if route_id is None:
        return cp.Goal()
    if route_id not in {r.id for r in await goal_options(db, user.id, today, sport)}:
        raise Invalid("Cette course n’est plus disponible.")
    route = (await db.execute(select(Route).options(load_only(*GOAL_COLUMNS)).where(
        Route.id == route_id, Route.user_id == user.id))).scalar_one_or_none()
    if route is None:
        raise Invalid("Cette course n’est plus disponible.")
    sig, day = signature(route), today.isoformat()
    plan = await get_plan(db, user.id)
    kept = (plan.goal_state or {}) if plan is not None else {}
    if kept.get("sig") == sig and kept.get("day") == day:
        return goal_of(route, kept.get("objective_s"), kept.get("estimate_s"))
    key = (user.id, sig, day)
    if key not in _PEEKED:
        times = None
        try:
            from app.routers import simulator

            times = await simulator.race_times(db, user.id, route.id)  # reads only
        except Exception:
            logger.exception("Coaching: the race's prediction failed for user %d (preview)", user.id)
        if len(_PEEKED) >= _PEEKED_MAX:
            _PEEKED.clear()
        _PEEKED[key] = times or (None, None)
    return goal_of(route, *_PEEKED[key])


async def goal_light(db: AsyncSession, plan: CoachingPlan) -> cp.Goal:
    """The plan's race as the last reading kept it (`goal_state`), without a prediction or a write: the calendar
    feed's (none: no race)."""
    route = await plan_route(db, plan)
    if route is None:
        return cp.Goal()
    kept = plan.goal_state or {}
    same = kept.get("route") == route.id
    return goal_of(route, kept.get("objective_s") if same else None, kept.get("estimate_s") if same else None)


def goal_ended(plan: CoachingPlan) -> dict | None:
    """{ended, name, from (date)} while the plan says it lost its race, else None."""
    kept = plan.goal_state or {}
    if not kept.get("ended"):
        return None
    try:
        return {"ended": kept["ended"], "name": kept.get("name") or "", "from": date.fromisoformat(kept["from"])}
    except (KeyError, TypeError, ValueError):
        return None


async def next_race(db: AsyncSession, user_id: int, after: date, today: date):
    """The athlete's first race on foot dated after `after` and still to come, None without one."""
    later = [r for r in await goal_options(db, user_id, today) if (rp.race_day(r) or after) > after]
    if not later:
        return None
    first = min(later, key=lambda r: (rp.race_day(r), r.id))
    return (await db.execute(select(Route).options(load_only(*GOAL_COLUMNS)).where(
        Route.id == first.id, Route.user_id == user_id))).scalar_one_or_none()


async def follow_goal(db: AsyncSession, plan: CoachingPlan, route, rows: list, today: date):
    """The plan's race, or None once it is deleted (or lost its date) or behind. A race behind with another race on
    foot after it: the plan goes on to that one from the next week, a recovery week first, and returns it. Else
    the plan goes on as « Progresser, sans course » from the next week — the Monday after the race, or after the
    week its deletion is seen — which becomes its week 0; this week's sessions stay as they are, the deleted race's
    own session goes. One line says so (`goal_state`) until that first week is over. Returns (route, rows)."""
    ended = goal_ended(plan)
    if ended is not None:
        if today >= ended["from"] + timedelta(weeks=1):
            plan.goal_state = None
        return None, rows
    rd = rp.race_day(route)
    kept = plan.goal_state or {}
    if rd is not None and rd >= today:
        return route, rows
    race_rows = [r for r in rows if r.kind == cp.RACE and r.status == PLANNED and r.day >= today
                 and r.origin == "auto"]
    if rd is not None:  # behind
        kind, start, name = PASSED, cp.monday_of(rd) + timedelta(weeks=1), route.name or ""
    elif plan.route_id or kept.get("route") or race_rows:  # deleted, or its date removed on its page
        kind, start = GONE, cp.monday_of(today) + timedelta(weeks=1)
        name = (route.name if route is not None else None) or next(
            ((r.structure or {}).get("text") for r in race_rows), None) or ""
    else:
        return None, rows  # « Progresser, sans course » from the start
    for r in race_rows:
        rows = [x for x in rows if x is not r]
        await db.delete(r)
    if kind == PASSED and rd is not None and (nxt := await next_race(db, plan.user_id, rd, today)) is not None:
        # another race on foot comes after it: the plan goes on to it, from a recovery week (cp.RECOVERY)
        plan.route_id, plan.start_monday = nxt.id, start
        plan.goal_state = None
        plan.adaptations = {start.isoformat(): {"reason": cp.RECOVERY, "factor": cp.RECOVERY_FACTOR, "after": name}}
        logger.info("Coaching: plan of user %d goes on from its race to route %d", plan.user_id, nxt.id)
        return nxt, rows
    plan.route_id, plan.start_monday = None, start
    plan.goal_state = {"ended": kind, "name": name, "from": start.isoformat()}
    return None, rows


def history(runs: list, rows: list[CoachingSession] | None = None) -> list:
    """What the level reads (coaching_plan.read_level): every run recorded, and the sessions ticked « Fait » by hand
    without one (an athlete without a watch has a history too)."""
    out = list(runs)
    out += [SimpleNamespace(day=r.day, minutes=r.done_minutes or r.minutes) for r in rows or ()
            if r.status == DONE and r.activity_id is None and r.kind != cp.RACE]
    return out


def level_state(level: cp.Level, today: date) -> dict:
    """What the plan keeps of the level it read (shown to the athlete with its reason, in the export)."""
    return {"weeks": level.weeks, "busy": level.busy, "median": level.median, "longest": level.longest,
            "history": level.history, "base": level.base, "day": today.isoformat()}


def level_of(plan: CoachingPlan) -> cp.Level | None:
    """The level the plan read when it was made, None for a plan made before the profiles."""
    if plan.intent not in cp.INTENTS or plan.level not in (cp.DEBUTANT, cp.REGULIER, cp.ENTRAINE):
        return None
    kept = plan.level_read or {}
    try:
        return cp.Level(plan.level, int(kept.get("weeks") or 0), int(kept.get("busy") or 0),
                        int(kept.get("median") or 0), int(kept.get("longest") or 0), bool(kept.get("history", True)),
                        int(kept.get("base") or plan.base_minutes))
    except (TypeError, ValueError):
        return cp.Level(plan.level)


def recent_runs(runs: list[st.Session], rows: list[CoachingSession], day: date) -> tuple[tuple[date, int], ...]:
    """What the single-session rule reads (coaching_plan.session_limit; Frandsen 2025): the athlete's real runs of
    the 30 days up to `day`, as (day, minutes) — every recorded run, in the plan or not, and the sessions ticked
    « Fait » without a recorded activity."""
    first = day - timedelta(days=cp.SPIKE_DAYS)
    out = [(s.day, int(round(s.minutes))) for s in runs if first <= s.day <= day]
    out += [(r.day, int(r.done_minutes or r.minutes)) for r in rows
            if r.status == DONE and r.activity_id is None and first <= r.day <= day]
    return tuple(sorted(out))


def doses_of(plan: CoachingPlan) -> tuple[date, ...]:
    """The Mondays a « dose » applies from (services/block_response.settle)."""
    return tuple(sorted(date.fromisoformat(k) for k, v in (plan.block_responses or {}).items() if (v or {}).get("dose")))


def inputs(plan: CoachingPlan, goal: cp.Goal, recent: tuple[tuple[date, int], ...] = (),
           occasions: tuple[cp.Occasion, ...] = ()) -> cp.Inputs:
    return cp.Inputs(plan.weekdays, plan.long_day, plan.base_minutes, plan.start_monday, goal,
                     dict(plan.adaptations or {}), recent, intent=plan.intent if plan.intent in cp.INTENTS else None,
                     level=plan.level if plan.intent in cp.INTENTS else None, fixed=fixed_of(plan),
                     peak=plan.peak_minutes, weekday=plan.weekday_minutes, sport=plan_sport(plan), doses=doses_of(plan),
                     occasions=occasions, pauses=pauses_of(plan), light=light_week(plan))


def own_rows(plan: CoachingPlan, rows: list) -> list:
    """The sessions of the plan's own sport: what its volume, its adaptation and the reading of its runs count (a
    ride added to a running plan is shown and matched with the rides, never counted in the running weeks)."""
    sport = plan_sport(plan)
    return [r for r in rows if cp.sport_of(r.structure, sport) == sport]


def other_rows(plan: CoachingPlan, rows: list) -> list:
    sport = plan_sport(plan)
    return [r for r in rows if cp.sport_of(r.structure, sport) != sport]


def match_all(plan: CoachingPlan, rows: list, acts: dict[str, list], today: date) -> bool:
    """`match`, each session against the activities of its own sport (a ride added to a running plan takes the
    day's ride, never its run)."""
    sport = plan_sport(plan)
    other = cp.BIKE if sport == cp.RUN else cp.RUN
    a = match(own_rows(plan, rows), acts[sport], today)
    b = match(other_rows(plan, rows), acts[other], today)
    return a or b


# ── the weekly sessions (docs/coaching.md › « Les séances de chaque semaine ») ──

def fixed_of(plan: CoachingPlan) -> tuple[cp.Fixed, ...]:
    """The plan's weekly sessions as the rules read them, by weekday; () without one. `weekly` holds them; a plan
    kept before 23 Dec 2026 had one at most, at the root (`day`, `minutes`, `name`): read as it is, written the new
    way at its next change. A value that no longer reads is left out."""
    kept = plan.fixed or {}
    out: dict[int, cp.Fixed] = {}
    for one in kept.get("weekly") or ([kept] if "day" in kept else []):
        try:
            day, minutes = int(one["day"]), int(one["minutes"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= day <= 6 or not cp.FIXED_RANGE[0] <= minutes <= cp.FIXED_RANGE[1]:
            continue
        name = str(one.get("name") or "").strip()
        before = (*cp.FIXED_NAMES_BEFORE, *(() if kept.get("weekly") else (cp.FIXED_NAME_FIRST,)))
        out[day] = cp.Fixed(day, minutes, cp.FIXED_NAME if name in ("", *before) else name)
    return tuple(out[d] for d in sorted(out))


def clean_fixed(day, minutes, name) -> cp.Fixed:
    """A weekly session as typed: a weekday, a duration (to 5 min, held to FIXED_RANGE), an optional name. Invalid
    says what is wrong, as the form shows it."""
    try:
        day = int(str(day).strip())
    except (TypeError, ValueError) as e:
        raise Invalid("Choisis le jour de cette séance.") from e
    if not 0 <= day <= 6:
        raise Invalid("Choisis le jour de cette séance.")
    try:
        minutes = int(cp.clamp(cp.round5(float(str(minutes).strip())), *cp.FIXED_RANGE))
    except (TypeError, ValueError) as e:
        raise Invalid("Indique la durée de cette séance.") from e
    return cp.Fixed(day, minutes, " ".join(str(name or "").split())[:cp.FIXED_NAME_MAX] or cp.FIXED_NAME)


def check_fixed(fixed: tuple[cp.Fixed, ...], days: tuple[int, ...], long_day: int) -> None:
    """Whether a plan running on `days` can hold these weekly sessions: never on the long run's day (the plan moves
    neither: the athlete chooses), one a day, FIXED_MAX at most; their weekdays join the days available, six at most
    with them (a rest day stays). Invalid says why not."""
    taken = [f.day for f in fixed]
    for day in taken:
        if day == long_day:
            raise Invalid(f"Ta sortie longue est le {JOURS_L[day]} : choisis un autre jour pour l’une ou l’autre.")
        if taken.count(day) > 1:
            raise Invalid(f"Tu as déjà une séance chaque {JOURS_L[day]}.")
    if len(fixed) > cp.FIXED_MAX:
        raise Invalid("Deux séances intenses par semaine au plus, en plus de ta sortie longue : une troisième fatigue "
                      "sans faire progresser davantage.")
    if len(set(days) | set(taken)) > 6:
        raise Invalid("Garde un jour de repos : 6 jours au plus, tes séances de chaque semaine comprises.")


def weekly_day(row: CoachingSession) -> int:
    """The weekday a weekly session comes back on: the one the plan wrote it on, even once this week's is moved."""
    return (row.auto_day or row.day).weekday()


def fixed_state(fixed: tuple[cp.Fixed, ...], plan: CoachingPlan | None = None) -> dict | None:
    """What the plan keeps of them (coaching_plans.fixed), with the weekdays the plan never sets one on by itself
    (`declined`, docs/coaching.md › « Les séances de chaque semaine »)."""
    out: dict = {"weekly": [{"day": f.day, "minutes": f.minutes, "name": f.name}
                            for f in sorted(fixed, key=lambda f: f.day)]} if fixed else {}
    declined = declined_days(plan) if plan is not None else []
    if declined:
        out["declined"] = declined
    off = (plan.fixed or {}).get("off") if plan is not None else None
    if off:
        out["off"] = off  # the days the athlete is not available (`set_off`): they outlive a weekly session's change
    kept = (plan.fixed or {}).get("pauses") if plan is not None else None
    if kept:
        out["pauses"] = kept  # … and so do the pauses (`set_pause`)
    strong = (plan.fixed or {}).get("strength") if plan is not None else None
    if strong:
        out["strength"] = strong  # … and what they said of the strength sessions (services/strength)
    club = (plan.fixed or {}).get("club") if plan is not None else None
    if club:
        out["club"] = club  # … and the club's sessions (services/club)
    corrected = (plan.fixed or {}).get("pace") if plan is not None else None
    if corrected:
        out["pace"] = corrected  # … and the threshold pace they corrected (services/plan_pace)
    light = light_week(plan) if plan is not None else None
    if light:
        out["light"] = light.isoformat()  # … and the lighter week they chose (`set_light_week`)
    return out or None


def light_week(plan: CoachingPlan) -> date | None:
    """The Monday of a lighter week the athlete chose (one every four weeks from it); None: the plan's own."""
    try:
        return cp.monday_of(date.fromisoformat((plan.fixed or {}).get("light") or ""))
    except (TypeError, ValueError):
        return None


def set_light_week(plan: CoachingPlan, day: date | None) -> None:
    rest = {k: v for k, v in (plan.fixed or {}).items() if k != "light"}
    if day is not None:
        rest["light"] = cp.monday_of(day).isoformat()
    plan.fixed = rest or None


def next_light_week(plan: CoachingPlan, today: date) -> date | None:
    """The next one after this week, by the rhythm chosen."""
    chosen, monday = light_week(plan), cp.monday_of(today) + timedelta(weeks=1)
    return None if chosen is None else monday + timedelta(weeks=(chosen - monday).days // 7 % cp.LIGHT_EVERY)


def declined_days(plan: CoachingPlan) -> list[int]:
    """The weekdays the plan never sets a fixed session on by itself (coaching_runs.habit): « Pas tous les
    mercredis », a fixed session removed or moved off that day by hand (and, before 26 Nov 2026, « Non, juste cette
    fois » to the question that asked)."""
    out = set()
    for value in (plan.fixed or {}).get("declined") or []:
        if isinstance(value, int) and 0 <= value <= 6:
            out.add(value)
    return sorted(out)


# « Je ne suis pas disponible ce jour » (the calendar's day detail, docs/coaching.md › « Les écrans »): the dates the
# athlete said they cannot run, kept with the plan (coaching_plans.fixed, under « off », beside the weekdays the plan
# never sets a fixed session on: both are the athlete's own constraints on days). The plan moves that day's session
# as it moves the session of a full agenda day (coaching_agenda.avoid, or the agenda's « away » days); a date behind
# is dropped the next time one is set.
OFF_MAX = 60  # choix pratique: dates kept at most


def off_days(plan: CoachingPlan) -> frozenset[date]:
    """The days the athlete said they are not available."""
    out = set()
    for value in (plan.fixed or {}).get("off") or []:
        try:
            out.add(date.fromisoformat(str(value)))
        except ValueError:
            continue
    return frozenset(out)


def set_off(plan: CoachingPlan, day: date, off: bool, today: date) -> None:
    """`day` marked unavailable (`off`) or available again. Only a day after today: today's session is never sent to
    another day (coaching_slots.place) — « Déplacer » moves it by hand."""
    if day <= today:
        raise Invalid("Choisis un jour à venir : la séance du jour se déplace avec « Déplacer ».")
    kept = {d for d in off_days(plan) if d >= today}
    kept = kept | {day} if off else kept - {day}
    if len(kept) > OFF_MAX:
        raise Invalid("Trop de jours indisponibles : retire-en avant d’en ajouter.")
    rest = {k: v for k, v in (plan.fixed or {}).items() if k != "off"}
    plan.fixed = {**rest, "off": sorted(d.isoformat() for d in kept)} if kept else (rest or None)


# « Faire une pause » (docs/coaching.md › « Faire une pause »): the days the athlete stops — ill, injured, on holiday:
# never which one — kept as the unavailable days are (coaching_plans.fixed, under « pauses »). Unlike an unavailable
# day, a paused day's session is not sent to another day: it is dropped, and the plan comes back gently
# (coaching_plan.pause_week).
PAUSED = "pause"  # the mark, in its structure, of a session a pause cancelled: it comes back if the pause goes


def pauses_of(plan: CoachingPlan) -> tuple[tuple[date, date], ...]:
    """The pauses, (first day, last day), from week 0 on, in order; two that touch are one."""
    spans = []
    for one in (plan.fixed or {}).get("pauses") or []:
        try:
            first, last = date.fromisoformat(str(one["from"])), date.fromisoformat(str(one["to"]))
        except (KeyError, TypeError, ValueError):
            continue
        first = max(first, plan.start_monday)
        if first <= last:
            spans.append((first, last))
    out: list[tuple[date, date]] = []
    for first, last in sorted(spans):
        if out and first <= out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], max(out[-1][1], last))
        else:
            out.append((first, last))
    return tuple(out)


def pause_days(plan: CoachingPlan) -> frozenset[date]:
    return frozenset(first + timedelta(days=i) for first, last in pauses_of(plan)
                     for i in range((last - first).days + 1))


def pause_at(plan: CoachingPlan, today: date) -> tuple[date, date] | None:
    """The pause running today, else the next one."""
    return next((span for span in pauses_of(plan) if span[1] >= today), None)


def set_pause(plan: CoachingPlan, rows: list[CoachingSession], first: date, last: date, today: date,
              now: datetime, runs: list | tuple = ()) -> date:
    """A pause from `first` to `last`, both from today on. Set today, it reaches back over the sessions already missed
    since the last session or run done (`runs`; PAUSE_BACK days at most): the athlete who says they are ill has often
    stopped before.
    A pause already running or to come is replaced. Returns its first day."""
    if first < today:
        raise Invalid("Choisis un jour à partir d’aujourd’hui.")
    if last < first:
        raise Invalid("La reprise est après le début de la pause.")
    if (last - first).days + 1 > cp.PAUSE_MAX:
        raise Invalid(f"Une pause dure {cp.PAUSE_MAX} jours au plus : tu pourras la prolonger.")
    running = pause_at(plan, today)
    if first == today:
        if running is not None and running[0] < today:
            first = running[0]
        else:
            ran = max([r.day for r in rows if r.status == DONE] + [r.day for r in runs], default=date.min)
            missed = [r.day for r in rows if r.status == MISSED
                      and max(ran, today - timedelta(days=cp.PAUSE_BACK + 1)) < r.day < today]
            first = min(missed, default=today)
    asked = (_asked(plan, running) if running is not None else None) or today
    _keep_pauses(plan, [*(span for span in pauses_of(plan) if span[1] < today), (first, last)], asked)
    _hold(plan, rows, now)
    return first


def end_pause(plan: CoachingPlan, rows: list[CoachingSession], today: date, now: datetime) -> None:
    """« Je reprends »: the pause running ends yesterday; one still to come, or set this very day, goes as if it had
    never been."""
    span = pause_at(plan, today)
    if span is None:
        return
    others = [x for x in pauses_of(plan) if x != span]
    undone = span[0] >= today or _asked(plan, span) == today
    _keep_pauses(plan, others if undone else [*others, (span[0], today - timedelta(days=1))])
    _hold(plan, rows, now)


def _asked(plan: CoachingPlan, span: tuple[date, date]) -> date | None:
    """The day this pause was set."""
    for one in (plan.fixed or {}).get("pauses") or []:
        if one.get("to") == span[1].isoformat() and one.get("set"):
            return date.fromisoformat(one["set"])
    return None


def _keep_pauses(plan: CoachingPlan, spans: list[tuple[date, date]], asked: date | None = None) -> None:
    """`asked`: the day the last of them was set."""
    rest = {k: v for k, v in (plan.fixed or {}).items() if k != "pauses"}
    kept = [{"from": a.isoformat(), "to": b.isoformat()} for a, b in sorted(spans)]
    if kept and asked is not None:
        kept[-1]["set"] = asked.isoformat()
    plan.fixed = {**rest, "pauses": kept} if kept else (rest or None)


def _hold(plan: CoachingPlan, rows: list[CoachingSession], now: datetime) -> None:
    """The sessions there already, brought in step with the pauses: those of a paused day are dropped, neither to do
    nor missed; those a pause had dropped come back when their day is free again. A session added later, during the
    pause, is the athlete's and stays."""
    days = pause_days(plan)
    for row in rows:
        mark = bool((row.structure or {}).get(PAUSED))
        if (row.status == PLANNED and row.origin == "auto" and not row.pinned and row.day in days
                and row.auto_day is not None and row.auto_day not in days):
            row.day = row.auto_day  # the plan had sent it there from a day it can still take
            row.slot_min, row.slot_flag, row.slot_chosen = None, None, False
            touch(row, now)
        if (row.day in days and row.status in (PLANNED, MISSED) and row.kind != cp.RACE
                and not cp.is_event(row.structure)):
            row.status, row.manual, row.structure = CANCELLED, False, {**(row.structure or {}), PAUSED: True}
            touch(row, now)
        elif mark and row.day not in days and row.status == CANCELLED:
            row.status, row.structure = PLANNED, {k: v for k, v in (row.structure or {}).items() if k != PAUSED}
            touch(row, now)


def decline(plan: CoachingPlan, day: int) -> None:
    """`day` kept among the declined weekdays: the habit never sets a fixed session on it again."""
    plan.fixed = {**(plan.fixed or {}), "declined": sorted(set(declined_days(plan)) | {int(day)})}


FIXED_NEXT = {-1: "la veille", 1: "le lendemain"}


def fixed_warnings(fixed: tuple[cp.Fixed, ...], long_day: int) -> list[str]:
    """« Ta séance du samedi est la veille de ta sortie longue : deux jours durs de suite. » — said where a weekly
    session is set, and of two of them side by side (Stanley 2013: 48 h after a hard effort); nothing is moved (the
    athlete chose the days; the weeks say nothing of it)."""
    out = [f"Ta séance du {JOURS_L[f.day]} est {word} de ta sortie longue : deux jours durs de suite."
           for f in fixed for gap, word in FIXED_NEXT.items() if (f.day - long_day) % 7 == gap % 7]
    out += [f"Tes séances du {JOURS_L[a.day]} et du {JOURS_L[b.day]} se suivent : deux jours durs de suite."
            for i, a in enumerate(fixed) for b in fixed[i + 1:] if cp.circular(a.day, b.day) == 1]
    return out


def put_fixed(plan: CoachingPlan, fixed: tuple[cp.Fixed, ...]) -> None:
    """The weekly sessions as a person sets them, kept on the plan (checked first: Invalid, nothing changed). A
    weekday one leaves — removed, or moved to another day — is declined: a habit read there would otherwise set it
    again the next week. The plan is written around them at its next reading (`sync`: the one regeneration path) —
    the sessions still to come that the plan may rewrite follow, from today; what a person pinned, moved, edited or
    did stays."""
    check_fixed(fixed, plan.weekdays, plan.long_day)
    for day in sorted({f.day for f in fixed_of(plan)} - {f.day for f in fixed}):
        decline(plan, day)
    plan.fixed = fixed_state(fixed, plan)


def add_fixed(plan: CoachingPlan, one: cp.Fixed) -> None:
    """« Chaque semaine », ticked on a session added in the calendar."""
    put_fixed(plan, (*fixed_of(plan), one))


def change_fixed(plan: CoachingPlan, day: int, one: cp.Fixed) -> None:
    """The weekly session of weekday `day` changed (its day, its duration, its name), for every week to come."""
    kept = fixed_of(plan)
    if day not in {f.day for f in kept}:
        raise Invalid("Cette séance ne revient plus chaque semaine.")
    put_fixed(plan, (*(f for f in kept if f.day != day), one))


# ── the plan's rows ─────────────────────────────────────────────────────────

async def get_plan(db: AsyncSession, user_id: int) -> CoachingPlan | None:
    return (await db.execute(select(CoachingPlan).where(CoachingPlan.user_id == user_id))).scalar_one_or_none()


async def sessions_of(db: AsyncSession, plan: CoachingPlan) -> list[CoachingSession]:
    return list((await db.execute(select(CoachingSession).where(CoachingSession.plan_id == plan.id)
                                  .order_by(CoachingSession.day, CoachingSession.id))).scalars().all())


def clean_days(values) -> tuple[int, ...]:
    out = set()
    for v in values or ():
        try:
            d = int(v)
        except (TypeError, ValueError):
            continue
        if 0 <= d <= 6:
            out.add(d)
    return tuple(sorted(out))


class Invalid(ValueError):
    """What the athlete typed cannot make a plan; its message is shown as is."""


def clean_answers(days, long_day, base) -> tuple[tuple[int, ...], int, int]:
    """The onboarding's days, long-run day and starting volume as the plan keeps them; Invalid says what is missing.
    One reading for the plan that is saved and for the week the screen previews (first_goal, coaching_view)."""
    days = clean_days(days)
    # 2 to 6 days, so one rest day at least — (H): rest days go with fewer overuse injuries in endurance athletes
    # (Ristolainen 2014, whose own threshold is two); the least, 2 days, is a practical choice (docs/coaching.md)
    if not 2 <= len(days) <= 6:
        raise Invalid("Choisis entre 2 et 6 jours.")
    try:
        long_day = int(long_day)
    except (TypeError, ValueError):
        long_day = cp.default_long_day(days)
    if long_day not in days:
        long_day = cp.default_long_day(days)
    try:
        base = int(cp.clamp(cp.round5(float(base)), *cp.BASE_RANGE))
    except (TypeError, ValueError) as e:
        raise Invalid("Indique ton volume de départ.") from e
    return days, long_day, base


def clean_peak(value, base: int, sport: str = cp.RUN) -> int | None:
    """« Semaines de pic »: the peak weeks' minutes as the plan keeps them — empty or unreadable: None (the plan's
    own, scaled to the race); else held to the sport's range (cp.peak_range) and never under the starting volume."""
    try:
        peak = int(cp.clamp(cp.round5(float(value)), *cp.peak_range(sport)))
    except (TypeError, ValueError):
        return None
    return max(peak, base)


def clean_weekday(value, sport: str = cp.RUN) -> int | None:
    """« En semaine, par jour »: the most a session from Monday to Friday may last — one of the choices offered (the
    nearest below, never under the shortest); empty or unreadable: None (« Auto »)."""
    try:
        minutes = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None
    choices = cp.weekday_choices(sport)
    return max((m for m in choices if m <= minutes), default=choices[0])


def clean_intent(value, has_race: bool) -> str | None:
    """The intent the start screen sent; None when none was sent (a screen opened before the profiles: the plan
    keeps the rules it was made with). « Préparer une course » needs a race; the two others aim at none."""
    if value is None or str(value).strip() == "":
        return None
    value = str(value).strip()
    if value not in cp.INTENTS:
        raise Invalid("Choisis ce que tu veux : garder la forme, progresser ou préparer une course.")
    if value == cp.COURSE and not has_race:
        raise Invalid("Choisis ta course, ou ajoute-la.")
    return value


KEEP = object()  # an answer of save_plan the screen did not ask (a screen opened before): left as it was


async def save_plan(db: AsyncSession, user: User, c: Clock, *, route_id: int | None, days, long_day,
                    base, moments=None, race: Route | None = None, intent: str | None = None,
                    peak: Any = KEEP, sport: Any = KEEP, weekday: Any = KEEP) -> CoachingPlan:
    """The onboarding's answers kept: a new plan, or the same one made again (« Refaire le plan »: week 0 is this
    week again, what the ressenti changed is forgotten; the sessions done, past or edited by a person stay).
    `race`: a race just typed (new_race), stored in « Mes courses » and aimed at instead of `route_id`. The weekly sessions stay; answers they do not fit are refused (`check_fixed`). `peak`:
    « Semaines de pic » as typed (empty: the plan's own), KEEP: as it was (a screen opened before it). `sport`:
    « course » or « velo » (docs/coaching.md › « Le vélo »), KEEP: as it was (a screen opened before it). `weekday`:
    « En semaine, par jour » as typed (empty: « Auto »), KEEP: as it was."""
    days, long_day, base = clean_answers(days, long_day, base)
    plan = await get_plan(db, user.id)
    sport = plan_sport(plan) if sport is KEEP else clean_sport(sport)
    if plan is not None:
        check_fixed(fixed_of(plan), days, long_day)
    if intent in (cp.ENTRETIEN, cp.PROGRESSER):  # no race aimed at
        route_id, race = None, None
    if race is not None:
        route_id = None
    elif route_id is not None and route_id not in {r.id for r in await goal_options(db, user.id, c.today, sport)}:
        raise Invalid("Cette course n’est plus disponible.")
    # the level, read again each time the plan is made (never asked; a plan made before the profiles has none) —
    # read before anything changes on the plan, on the activities of the sport it trains
    level = None if intent is None else cp.read_level(
        history(await runs_of(db, user.id, c, sport), own_rows(plan, await sessions_of(db, plan))
                if plan is not None else []), c.today, base)
    if race is not None:
        route_id = await keep_race(db, race)
    if plan is None:
        plan = CoachingPlan(user_id=user.id)
        db.add(plan)
        new_feed_token(plan)
    else:
        await forget_ai(db, plan, c.today, c.now)
    plan.route_id, plan.days, plan.long_day, plan.base_minutes = route_id, ",".join(map(str, days)), long_day, base
    if peak is not KEEP:
        plan.peak_minutes = clean_peak(peak, base, sport)
    if weekday is not KEEP:
        plan.weekday_minutes = clean_weekday(weekday, sport)
    plan.intent = intent
    plan.sport = cp.BIKE if sport == cp.BIKE else None
    plan.level, plan.level_read = (level.level, level_state(level, c.today)) if level is not None else (None, None)
    plan.start_monday, plan.adaptations, plan.generated_at = cp.monday_of(c.today), None, c.now
    plan.block_responses = None  # its blocks start again
    plan.goal_state = None  # the race's times are read again; a lost race's line goes
    if moments is not None:  # when the athlete can run (the onboarding's chips; None: left as it was)
        ag.set_moments(plan, moments)
    await db.flush()
    return plan


async def set_availability(db: AsyncSession, plan: CoachingPlan, c: Clock, days, long_day, weekday: Any = KEEP) -> None:
    """« Modifier mon plan » › « Mes disponibilités »: the days to run, the long run's and the time a weekday leaves. They do not
    depend on the race (owner, 24 Dec 2026: « ce n'est pas lié à l'objectif les dispo »): the plan keeps its goal,
    its volume and its progress, and only its sessions to come are written on the new days. Invalid: nothing written."""
    days, long_day, _ = clean_answers(days, long_day, plan.base_minutes)
    check_fixed(fixed_of(plan), days, long_day)
    limit = plan.weekday_minutes if weekday is KEEP else clean_weekday(weekday, plan_sport(plan))
    if (days, long_day, limit) == (tuple(plan.weekdays), plan.long_day, plan.weekday_minutes):
        return
    await forget_ai(db, plan, c.today, c.now)
    plan.days, plan.long_day, plan.weekday_minutes = ",".join(map(str, days)), long_day, limit
    await db.flush()


async def forget_ai(db: AsyncSession, plan: CoachingPlan, today: date, now: datetime) -> None:
    """« Refaire le plan » writes every session to come from the new answers: those the AI adjustment had changed for
    the former plan too. Kept, they left the first two weeks as they were (its horizon), whatever volume was chosen.
    Their mark goes and they come back to the day the generator gave them; a session it had added goes. What a
    person edited, did, missed or removed stays."""
    for row in own_rows(plan, await sessions_of(db, plan)):
        structure = row.structure or {}
        if (not structure.get("ai") or row.origin != "auto" or row.pinned or row.status != PLANNED or row.day < today
                or row.form or marked(row)):
            continue
        if row.auto_day is None:
            await db.delete(row)
            continue
        row.structure = {k: v for k, v in structure.items() if k != "ai"}
        if row.day != row.auto_day and row.auto_day >= today:
            row.day, row.slot_min, row.slot_flag, row.slot_chosen = row.auto_day, None, None, False
        touch(row, now)
    await db.flush()


async def delete_plan(db: AsyncSession, user_id: int) -> None:
    """« Arrêter le coaching »: the plan and its sessions go (cascade), and with them the sharing: the coaches'
    links and the codes not used yet."""
    await db.execute(delete(CoachingSession).where(CoachingSession.user_id == user_id))
    await db.execute(delete(CoachingPlan).where(CoachingPlan.user_id == user_id))  # its AI adjustments with it
    # the AI's answers go too, « Discuter de mon plan » with its consent; their cost (tokens) stays
    from app.models.plan_ai import PlanAiCall, PlanMessage

    await db.execute(update(PlanAiCall).where(PlanAiCall.user_id == user_id).values(proposal=None))
    await db.execute(delete(PlanMessage).where(PlanMessage.user_id == user_id))
    await db.execute(update(User).where(User.id == user_id).values(plan_chat_consent_at=None))
    await ag.clear(db, user_id)  # « Mon agenda »: the addresses and the busy time read from them
    await db.execute(delete(CoachingLink).where(CoachingLink.athlete_id == user_id))
    await db.execute(delete(CoachingInvite).where(CoachingInvite.athlete_id == user_id))


def touch(row: CoachingSession, now: datetime) -> None:
    """A change a calendar must see: the feed's SEQUENCE and LAST-MODIFIED."""
    row.seq = (row.seq or 0) + 1
    row.updated_at = now


# ── matching with the recorded activities ───────────────────────────────────

def match(rows: list, runs: list, today: date) -> bool:
    """Each session against the runs of its local day; True when a row changed.
    - a run on the session's day marks it done and is linked to it; several that day: the closest duration first;
      its minutes are the activity's;
    - a session ticked « Fait » by hand takes the run when it arrives; one ticked « Pas faite » by hand is left alone;
    - a link whose activity is gone (deleted, or no longer that day's) is undone, the session read again;
    - a planned session whose day is over, without a run: missed."""
    changed = False
    by_day: dict[date, list] = {}
    for s in runs:
        by_day.setdefault(s.day, []).append(s)
    since = today - timedelta(days=MATCH_DAYS)  # within the runs read (sante_training.HISTORY_DAYS)
    live = [r for r in rows if r.status != CANCELLED and since <= r.day <= today]
    for r in live:
        acts = {s.id: s for s in by_day.get(r.day, [])}
        if r.activity_id is not None and r.activity_id not in acts:
            r.activity_id, changed = None, True
        if r.activity_id is None and r.status == DONE and not r.manual:
            r.status, r.done_minutes, changed = PLANNED, None, True
        if r.activity_id is not None:
            minutes = int(round(acts[r.activity_id].minutes))
            if r.status != DONE or r.done_minutes != minutes:
                r.status, r.done_minutes, changed = DONE, minutes, True
    linked = {r.activity_id for r in rows if r.activity_id is not None}
    for day in sorted({r.day for r in live}):
        free = [s for s in by_day.get(day, []) if s.id not in linked]
        open_rows = [r for r in live if r.day == day and r.activity_id is None
                     and not (r.manual and r.status == MISSED)]
        pairs = sorted(((abs(r.minutes - s.minutes), r.id or 0, s.id, r, s) for r in open_rows for s in free),
                       key=lambda p: p[:3])
        used_rows, used_runs = set(), set()
        for _gap, _rid, sid, r, s in pairs:
            if id(r) in used_rows or sid in used_runs:
                continue
            used_rows.add(id(r))
            used_runs.add(sid)
            linked.add(sid)
            r.activity_id, r.status, r.done_minutes, changed = sid, DONE, int(round(s.minutes)), True
    for r in live:
        if r.status == PLANNED and r.day < today:
            r.status, changed = MISSED, True
    return changed


def misfit(row, run) -> bool:
    """The run linked to this session does not look like it: its duration is more than FIT away from the planned
    one. It stays linked (the day's run is the day's load) and is said so — « Fait autrement » — with the way out
    (« Ce n’est pas cette séance »). Never for the race: its time is what it is."""
    if run is None or row.kind == cp.RACE or not row.minutes or cp.is_event(row.structure):
        return False  # an event's time is PaceForge's guess: the run is the event, however long
    return abs(float(run.minutes) - row.minutes) > FIT * row.minutes


# what became of a session, planned against done (owner, 20 Dec 2026: « voir ce qui était prévu vs ce qui a été fait
# dans le calendrier »): done, shortened (run under 1 - FIT of its planned time: the threshold of « Fait autrement »),
# replaced (a run read as another session took its place: coaching_runs), or missed
FAITE, RACCOURCIE, REMPLACEE, MANQUEE = "faite", "raccourcie", "remplacee", "manquee"
OUTCOME_WORD = {FAITE: "faite", RACCOURCIE: "raccourcie", REMPLACEE: "remplacée", MANQUEE: "pas faite"}


def planned_minutes(row) -> int:
    """The minutes the session was planned with: a run's reading may have set the session to the run's own
    duration (coaching_runs), the plan's are on the state it kept."""
    answer = (row.structure or {}).get("answer")
    was = answer.get("was") if isinstance(answer, dict) else None
    if isinstance(was, dict) and was.get("minutes"):
        return int(was["minutes"])
    return int(row.minutes or 0)


def outcome(row, did: float | None = None) -> str | None:
    """What became of the session: FAITE, RACCOURCIE, REMPLACEE, MANQUEE; None while it is still to do (or
    cancelled). `did`: the minutes run (the linked run's, else the ones ticked by hand)."""
    if row.status == MISSED:
        return MANQUEE
    if row.status != DONE:
        return None
    answer = (row.structure or {}).get("answer")
    was = answer.get("was") if isinstance(answer, dict) else None
    if isinstance(was, dict) and was.get("kind") and was.get("kind") != row.kind:
        return REMPLACEE
    did = did if did is not None else (row.done_minutes or row.minutes)
    meant = planned_minutes(row)
    if row.kind != cp.RACE and not cp.is_event(row.structure) and meant and did < (1 - FIT) * meant:
        return RACCOURCIE
    return FAITE


def replaced_title(row) -> str | None:
    """The session a run took the place of: « Fractionné »; None when it was not replaced."""
    answer = (row.structure or {}).get("answer")
    was = answer.get("was") if isinstance(answer, dict) else None
    if not isinstance(was, dict) or not was.get("kind") or was.get("kind") == row.kind:
        return None
    from app.services import coaching_view as cv

    return cv.name_of(was["kind"], was.get("structure"))


def hors_plan(runs: list, rows: list) -> list:
    """The runs no session holds."""
    linked = {r.activity_id for r in rows if r.activity_id is not None}
    return [s for s in runs if s.id not in linked]


# ── the adaptation, kept on the plan ────────────────────────────────────────

def planned_by_week(rows: list) -> dict[date, float]:
    """{Monday: minutes planned}: every session of the week not cancelled, the race left out (a session done keeps
    the minutes it was planned with)."""
    out: dict[date, float] = {}
    for r in rows:
        if r.status != CANCELLED and r.kind != cp.RACE:
            out[cp.monday_of(r.day)] = out.get(cp.monday_of(r.day), 0) + planned_minutes(r)
    return out


def read_adaptations(plan: CoachingPlan, rows: list, done: dict[date, float], today: date,
                     fresh_base: int | None, low: list[date] | None = None, targets: dict | None = None,
                     races: set[date] | None = None) -> bool:
    """This week's and next week's adaptation read again from the sessions (coaching_plan.adaptation) and kept on
    the plan with their reason; the weeks behind keep what they were given. Week 0 (the week the plan was made, or
    made again) is always as chosen. A restart keeps the base it was first given. `low`: the low mornings of an
    athlete who turned the form option on (three within five days lighten the next week: one reduction, the larger
    of it and the ressenti's). `targets`: the plan's weeks as they stand (coaching_plan.week_targets): with them, a
    week the last one was run well under its plan starts from what was run (coaching_plan.under_done). True when
    something changed."""
    facts = [cp.Fact(r.day, r.kind, r.status, r.ressenti) for r in rows if r.status != CANCELLED]
    planned = planned_by_week(rows) if targets is not None else None
    if planned:  # a week a pause or a race on the way (`races`) cut short says nothing of what the athlete can run
        cut = {cp.monday_of(d) for d in pause_days(plan)} | (races or set())
        planned = {m: v for m, v in planned.items() if m not in cut}
    kept = dict(plan.adaptations or {})
    m0 = cp.monday_of(today)
    for week, closed in ((m0, True), (m0 + timedelta(weeks=1), False)):
        if week < plan.start_monday:
            continue  # a week before week 0 (the plan lost its race: this week stays as it was)
        key = week.isoformat()
        mine, before = (targets or {}).get(week) or {}, (targets or {}).get(week - timedelta(weeks=1)) or {}
        new = cp.adaptation(facts, week, done, fresh_base, closed, planned=planned, target=mine.get("planned"),
                            capped_before=bool(before.get("capped"))) if week > plan.start_monday else None
        if low and week > plan.start_monday and cp.form_week(low, week):
            new = cp.with_form(new)
        old = kept.get(key)
        if new and old and new["reason"] == old.get("reason") == "reprise":
            new = old
        if week == plan.start_monday and old and old.get("reason") == cp.RECOVERY:
            new = old  # the recovery week after the race the plan went on from (follow_goal) stays as given
        if new:
            kept[key] = new
        else:
            kept.pop(key, None)
    if kept != (plan.adaptations or {}):
        plan.adaptations = kept or None
        return True
    return False


# ── regeneration ────────────────────────────────────────────────────────────

def replaceable(row: CoachingSession, today: date) -> bool:
    """What a regeneration may rewrite: a generated session still to come that nobody edited, did or missed."""
    return (row.origin == "auto" and not row.pinned and row.status == PLANNED and row.day >= today
            and not row.form  # what a low morning lightened or moved stays (services/coaching.lighten)
            and not marked(row)  # … and what a run read « une séance intense » changed (coaching_runs)
            and not (row.structure or {}).get("ai"))  # … and what the AI adjustment changed (services/plan_ai)


def yields(row: CoachingSession, today: date) -> bool:
    """A session the plan may move, ease or give the place of to another: `replaceable`, and neither a weekly
    session whose content is the athlete's nor an event."""
    return replaceable(row, today) and not cp.is_held(row.structure)


def marked(row: CoachingSession) -> bool:
    """A session a run's answer changed (services/coaching_runs): eased, moved, postponed — kept as it is by every
    later reading, until the reading is corrected."""
    return bool((row.structure or {}).get("why"))


def _race_takes(row: CoachingSession, g, today: date) -> bool:
    """A race found out after its day was written or emptied by hand (`g`: what the generator writes there): it is
    still the race's day. Never over a session done, a pause, nor the race itself once a person took it off."""
    def race(kind: str, structure: dict | None) -> bool:
        return kind == cp.RACE or cp.is_event(structure) and bool((structure or {}).get("race"))
    return (race(g.kind, g.structure) and not race(row.kind, row.structure) and not cp.is_held(row.structure)
            and row.status in (PLANNED, CANCELLED) and (row.auto_day or row.day) >= today
            and not replaceable(row, today) and not (row.structure or {}).get(PAUSED))


async def apply(db: AsyncSession, plan: CoachingPlan, rows: list[CoachingSession], weeks: list[cp.Week], today: date,
          now: datetime) -> list[CoachingSession]:
    """The generated sessions from today on written over the replaceable rows, each found by the day the generator
    gave it (`auto_day`: a session moved by a person keeps it, so its old day is not filled again; one a coach
    removed stays as a cancelled row for the same reason). Rows are updated in place: a session keeps its id (the
    calendar feed's UID). Returns the rows as they now stand."""
    generated = {s.day: s for w in weeks for s in w.sessions if s.day >= today}
    by_auto = {r.auto_day: r for r in rows if r.auto_day is not None}
    events = {day for day, g in generated.items() if cp.is_event(g.structure)}
    for r in rows:  # what the agenda had sent elsewhere: an event is on its own day, and has it to itself
        if (r.auto_day is not None and r.auto_day != r.day and replaceable(r, today)
                and (r.auto_day in events or r.day in events)):
            r.day, r.slot_min, r.slot_flag, r.slot_chosen = r.auto_day, None, None, False
            touch(r, now)
    # a weekly session a person moved keeps its new day, and its content still follows (the plan's, or « Contenu libre »)
    written = {s.day: s for w in weeks for s in w.sessions if cp.is_weekly(s.structure)}
    for r in rows:
        w = written.get(r.auto_day) if r.auto_day is not None and r.auto_day != r.day else None
        if (w is not None and r.status == PLANNED and r.day >= today and not r.form and cp.is_weekly(r.structure)
                and not {"why", "ai", "cible", "not", "answer"} & set(r.structure or {})
                and (r.kind, r.minutes, r.structure) != (w.kind, w.minutes, w.structure)):
            r.kind, r.minutes, r.structure = w.kind, w.minutes, w.structure
            touch(r, now)
    out = list(rows)
    for day, g in generated.items():
        row = by_auto.get(day)
        if row is not None and _race_takes(row, g, today):
            if row.status == CANCELLED or row.day == day and row.origin == "auto" and not row.pinned:
                row.status, row.origin, row.pinned, row.form, row.day = PLANNED, "auto", False, None, day
                row.kind, row.minutes, row.structure = g.kind, g.minutes, g.structure
                row.slot_min, row.slot_flag, row.slot_chosen = None, None, False
                touch(row, now)
                continue
            row.auto_day = None  # what a person wrote there stays, beside the race
            row = None
        if row is None:
            row = CoachingSession(plan_id=plan.id, user_id=plan.user_id, day=day, auto_day=day, kind=g.kind,
                                  minutes=g.minutes, structure=g.structure, status=PLANNED, origin="auto",
                                  manual=False, pinned=False, seq=0, updated_at=now)
            db.add(row)
            out.append(row)
        elif replaceable(row, today) and (row.kind, row.minutes, row.structure) != (g.kind, g.minutes, g.structure):
            if cp.is_event(row.structure) != cp.is_event(g.structure):  # the hour was the event's, or the session's
                row.slot_min, row.slot_flag, row.slot_chosen = None, None, False
            row.kind, row.minutes, row.structure = g.kind, g.minutes, g.structure
            touch(row, now)
    for row in rows:
        if row.auto_day is not None and replaceable(row, today) and row.auto_day not in generated:
            out.remove(row)
            await db.delete(row)
    return sorted(out, key=lambda r: (r.day, r.id or 0))


@dataclass
class State:
    """What a page needs once the plan is in sync."""
    plan: CoachingPlan
    clock: Clock
    goal: cp.Goal
    rows: list[CoachingSession]
    runs: list
    weeks: list[cp.Week]
    inputs: cp.Inputs
    low: tuple[date, ...] = ()  # the low mornings, only for an athlete who turned the form option on
    agenda: cs.Agenda | None = None  # the busy time of an athlete who gave a calendar address, once it is read
    usual: str | None = None  # the moment they really train most often (their runs' start times)
    others: list = field(default_factory=list)  # the activities of the other sport (a ride added to a running plan)
    gym: dict = field(default_factory=dict)  # {day: minutes} of the strength sessions recorded (services/strength)


async def sync(db: AsyncSession, plan: CoachingPlan, user: User, now: datetime | None = None, *,
               settle: bool = True, watch: bool = True) -> State:
    """The plan brought up to date: the sessions matched with the runs, the missed ones marked, the adaptation read
    again, the sessions to come regenerated (only those a regeneration may rewrite), then a run that is not the
    planned session read and the plan updated by itself (services/coaching_runs.settle; the plan is then read once
    more, as after any change). Idempotent: a second call writes nothing. `watch`: the athlete's watch is brought
    in step when the sessions it holds changed (services/watch_targets; False for a follower's reading: a follower's
    page never queues it)."""
    c = await clock(db, user, now)
    acts = await activities_of(db, user.id, c)
    sport = plan_sport(plan)
    runs = acts[sport]  # the plan's own sport: its runs, or its rides for a cycling plan
    others = acts[cp.BIKE if sport == cp.RUN else cp.RUN]
    # one reading at a time per plan (the page, the coach's, the daily round): the second waits, then sees what the
    # first wrote, so a session is never generated twice
    await db.execute(select(CoachingPlan.id).where(CoachingPlan.id == plan.id).with_for_update())
    rows = await sessions_of(db, plan)
    match_all(plan, rows, acts, c.today)
    route, rows = await follow_goal(db, plan, await plan_route(db, plan), rows, c.today)
    if route is None:
        goal = cp.Goal()
    else:
        goal = goal_of(route, *await race_times(db, plan, route, c.today))
    fresh = cp.starting_minutes(weekly_minutes(runs, c.today))
    had_form = plan.form_on_at is not None
    low = await read_form(db, plan, user, c)  # nothing is read of Santé unless the athlete turned the option on
    if had_form and plan.form_on_at is None:  # the consent is no longer given: the form's marks were just cleared
        rows = await sessions_of(db, plan)
    mine = own_rows(plan, rows)
    done_minutes = done_by_week(runs, mine)
    # a block just ended: what it changed for the athlete, and whether the plan adds to the next (block_response)
    from app.services import block_response

    await block_response.settle(
        db, plan, user, inputs(plan, goal),
        [cp.Fact(r.day, r.kind, r.status, r.ressenti) for r in mine if r.status != CANCELLED],
        done_minutes, planned_by_week(mine), low, c)
    targets = cp.week_targets(inputs(plan, goal), cp.monday_of(c.today) + timedelta(weeks=1))
    # a plan that just lost its race starts again next Monday: until then nothing of this week is rewritten
    since = max(c.today, plan.start_monday)
    # the events the athlete comes to and their races on the way: the plan is written around them
    from app.services import coaching_around, coaching_events

    occasions, starts = await coaching_events.occasions(db, user.id, acts, sport, c, since, goal, plan.start_monday)
    from app.services import club

    occasions = (*occasions, *club.occasions(plan))  # … and the club's sessions they said
    read_adaptations(plan, mine, done_minutes, c.today, fresh, low, targets, coaching_around.race_weeks(occasions))
    inp = inputs(plan, goal, recent_runs(runs, own_rows(plan, rows), since), occasions)
    weeks = cp.build(inp, since)
    rows = await apply(db, plan, rows, weeks, since, c.now)
    if c.today in low:
        rows = lighten_today(db, plan, rows, inp, c)
    # « Mon agenda »: each session's time in a free slot, a full day's session sent to another day; without an
    # address, nothing (and what a removed address had placed is undone)
    agenda, has_address = await ag.agenda_of(db, plan.user_id, c.zone, c.today)
    usual = ag.usual_moment(runs, c.today) if agenda is not None else None
    local = c.now.astimezone(c.zone)

    def movable(row: CoachingSession) -> bool:  # a weekly session keeps its day: it is the athlete's
        return yields(row, c.today) and not cp.is_weekly(row.structure)

    def changed(row: CoachingSession) -> None:
        touch(row, c.now)
    # « Je ne suis pas disponible ce jour », and the days of a pause: no other day's session is sent there
    off = frozenset(d for d in off_days(plan) | pause_days(plan) if d > c.today)
    if agenda is not None:
        if off:  # a day the athlete said they are not available: as an « away » day of their calendar
            agenda = cs.Agenda(agenda.busy, agenda.away | off, agenda.until)
        ag.place(rows, agenda, plan, c.today, local.hour * 60 + local.minute, usual, movable, changed)
    else:
        if not has_address:
            ag.unplace(rows, c.today, movable, changed, off)
        if off:
            ag.avoid(rows, off, plan, c.today, movable, changed)
    for row in rows:  # an event has its own hour, whatever the agenda says
        if cp.is_event(row.structure) and row.status == PLANNED and row.day >= c.today:
            start = starts.get(int((row.structure or {}).get("event") or 0))
            if row.slot_min != start:
                row.slot_min = start
                changed(row)
    rows = sorted(rows, key=lambda r: (r.day, r.id or 0))
    match_all(plan, rows, acts, c.today)  # a session made just now for today takes today's run at once
    await db.flush()
    from app.services import strength

    state = State(plan, c, goal, rows, runs, weeks, inp, tuple(low), agenda, usual, others,
                  await strength.recorded(db, user.id, c.today, c.zone))
    if settle:
        from app.services import coaching_runs

        # a run that is not the session planned is read against the plan's own sport only
        done = await coaching_runs.settle(db, replace(state, rows=own_rows(plan, rows)), user)
        if done:  # read once more; again with the runs left to read when a fixed session was just set by itself
            return await sync(db, plan, user, c.now, settle=done == coaching_runs.AGAIN, watch=watch)
    # the AI adjustment (services/plan_ai), only for an athlete who turned it on: what changed since the last reading
    # queues a call, later and elsewhere (a task); nothing else here, and nothing at all while the feature is off
    if features.plan_ai_for(user) and getattr(user, "plan_ai_consent_at", None):
        from app.services import plan_ai

        await plan_ai.note(db, replace(state, rows=own_rows(plan, rows)), user, c.now)
    if watch:  # the sessions on the athlete's watch (services/watch_targets): nothing at all while it is off
        from app.services import watch_targets

        await watch_targets.note(db, state, user)
    return state


# ── the form: Santé's index, for an athlete who turned the option on ────────
# docs/coaching.md › « La forme ». Health data (GDPR art. 9): read only with the option on AND the health consent
# given; what is kept is the dates of the low mornings (never the index, a measurement or a reason), cleared when
# the option is turned off, the consent withdrawn or the plan deleted. A coach is never shown any of it.

HARD_KINDS = (cp.LONG, cp.QUALITY, cp.HILLS)  # what a low morning lightens (never the race)


def form_on(plan: CoachingPlan, user: User) -> bool:
    return plan.form_on_at is not None and health_consent.given(user)


def low_mornings(plan: CoachingPlan) -> list[date]:
    out = []
    for value in (plan.form_state or {}).get("low") or []:
        try:
            out.append(date.fromisoformat(value))
        except (TypeError, ValueError):
            continue
    return sorted(out)


async def form_offer(db: AsyncSession, plan: CoachingPlan, user: User, c: Clock) -> dict | None:
    """What the page shows of the option: None, not offered (no health consent, or Santé has no index: one yes/no
    asked of Santé, no value read); else {"on", "since"}."""
    if not health_consent.given(user):
        return None
    if plan.form_on_at is not None:
        return {"on": True, "since": plan.form_on_at}
    try:
        from app.services import sante

        return {"on": False, "since": None} if await sante.has_index(db, user.id, c.today, c.zone) else None
    except Exception:
        logger.exception("Coaching: Santé's index could not be asked for user %d", user.id)
        return None


async def set_form(db: AsyncSession, plan: CoachingPlan, user: User, on: bool, c: Clock) -> None:
    """The switch: on records when (only with the health consent and an index to read); off clears everything."""
    if not on:
        await clear_form(db, plan.user_id)
        return
    offer = await form_offer(db, plan, user, c)
    if offer is None:
        raise Invalid("Cette option demande tes données de santé et un indice de récupération dans Santé.")
    if not offer["on"]:
        plan.form_on_at, plan.form_state = c.now, None


async def clear_form(db: AsyncSession, user_id: int) -> None:
    """The form's stored state gone (the option turned off, the health consent withdrawn): when it was turned on,
    the low mornings, the weeks it lightened, the marks on its sessions — which the next regeneration then rewrites
    as the plan's own again; a session it had moved to an empty day goes."""
    plan = await get_plan(db, user_id)
    if plan is None:
        return
    plan.form_on_at, plan.form_state = None, None
    kept = {k: v for k, v in (plan.adaptations or {}).items() if (v or {}).get("reason") != cp.FORM}
    if kept != (plan.adaptations or {}):
        plan.adaptations = kept or None
    await db.execute(delete(CoachingSession).where(
        CoachingSession.user_id == user_id, CoachingSession.form == cp.MOVED, CoachingSession.auto_day.is_(None),
        CoachingSession.status == PLANNED))
    await db.execute(update(CoachingSession).where(CoachingSession.user_id == user_id,
                                                   CoachingSession.form.is_not(None)).values(form=None))
    await db.flush()


async def read_form(db: AsyncSession, plan: CoachingPlan, user: User, c: Clock) -> list[date]:
    """The low mornings (their dates), this morning's read from Santé when it has an index: once it is read the day
    is settled (idempotent, no flapping); while the night has not arrived it is asked again, at most every
    FORM_RETRY_MIN minutes. Without the option, nothing is read and [] comes back; a consent no longer given clears
    what was kept. Only today is ever read: the past mornings stay as they were seen."""
    if plan.form_on_at is None:
        return []
    if not health_consent.given(user):
        await clear_form(db, plan.user_id)
        return []
    today, kept = c.today.isoformat(), dict(plan.form_state or {})
    floor = (c.today - timedelta(days=cp.FORM_KEEP_DAYS)).isoformat()
    low = sorted({d for d in kept.get("low") or [] if isinstance(d, str) and floor <= d <= today})
    state: dict = kept if kept.get("day") == today else {"day": today, "seen": False, "checked": None}
    if not state.get("seen") and _due(state.get("checked"), c.now):
        reading = None
        try:
            from app.services import sante

            reading = await sante.morning_index(db, user.id, c.today, c.zone)
        except Exception:
            logger.exception("Coaching: this morning's index could not be read for user %d", user.id)
        state = {**state, "checked": c.now.isoformat()}
        if reading is not None:
            state["seen"] = True
            if reading["low"] and today not in low:
                low.append(today)
    state = {**state, "low": low}
    if state != (plan.form_state or {}):
        plan.form_state = state
    return [date.fromisoformat(d) for d in low]


def _due(checked: str | None, now: datetime) -> bool:
    try:
        return checked is None or now - datetime.fromisoformat(checked) >= timedelta(minutes=cp.FORM_RETRY_MIN)
    except (TypeError, ValueError):
        return True


def _taper(inp: cp.Inputs, day: date) -> bool:
    return cp.phase_of(cp.monday_of(day), inp) == "affutage"


def lighten_today(db: AsyncSession, plan: CoachingPlan, rows: list[CoachingSession], inp: cp.Inputs,
                  c: Clock) -> list[CoachingSession]:
    """A low morning: today's hard session (a quality session, a long run), generated and untouched, becomes an
    easy footing (coaching_plan.form_footing) and moves to the next available day of the week that keeps « never
    two hard days in a row » (coaching_plan.move_day), else is dropped. A session a person pinned or a coach wrote
    is left alone (the page offers « Alléger aujourd'hui »); in a taper week only the swap to a footing, its
    duration kept. Both rows are marked (`form`): a regeneration leaves them, a second reading changes nothing."""
    today, out = c.today, list(rows)
    for row in [r for r in rows if r.day == today and r.kind in HARD_KINDS and yields(r, today)]:  # a club's session is the athlete's: « Alléger aujourd'hui »
        taper = _taper(inp, today)
        was = (row.kind, row.minutes, row.structure)
        target = None
        if not taper:
            horizon = cp.monday_of(today) + timedelta(days=7)
            slots = [cp.Slot(r.day, r.kind, yields(r, today)) for r in out
                     if r.status != CANCELLED and today <= r.day <= horizon]
            target = cp.move_day(today, plan.weekdays, slots, row.kind, inp.goal.race_day)
        there = next((r for r in out if r.day == target and r.status != CANCELLED), None) if target else None
        minutes = cp.form_footing(row.minutes, taper)
        if there is not None:  # it takes that easy session's place: the day's footing is no longer than it was
            minutes = min(minutes, there.minutes)
        row.kind, row.minutes, row.structure, row.form = (cp.FOOTING, minutes,
                                                          cp.keep_sport(row.structure, cp.steady(minutes, 2)),
                                                          cp.LIGHTENED)
        touch(row, c.now)
        if there is not None:
            there.kind, there.minutes, there.structure, there.form = was[0], was[1], cp.once(was[2]), cp.MOVED
            touch(there, c.now)
        elif target is not None:
            moved = CoachingSession(plan_id=plan.id, user_id=plan.user_id, day=target, auto_day=None, kind=was[0],
                                    minutes=was[1], structure=cp.once(was[2]), status=PLANNED, origin="auto", manual=False,
                                    pinned=False, seq=0, updated_at=c.now, form=cp.MOVED)
            db.add(moved)
            out.append(moved)
    return sorted(out, key=lambda r: (r.day, r.id or 0))


def lighten_by_hand(plan: CoachingPlan, user: User, row: CoachingSession, inp: cp.Inputs, c: Clock) -> None:
    """« Alléger aujourd'hui »: the athlete's own tap on a session the plan would not change by itself (pinned, or a
    coach's) on a low morning. It becomes the same footing; nothing is moved (the session stays theirs to place)."""
    if not form_on(plan, user) or c.today not in low_mornings(plan):
        raise Invalid("Rien à alléger ce matin.")
    if row.day != c.today or row.status != PLANNED or row.kind not in HARD_KINDS or cp.is_event(row.structure):
        raise Invalid("Cette séance ne s’allège pas.")
    minutes = cp.form_footing(row.minutes, _taper(inp, c.today))
    row.kind, row.minutes, row.structure = cp.FOOTING, minutes, cp.keep_sport(row.structure, cp.steady(minutes, 2))
    row.form, row.pinned, row.origin = cp.LIGHTENED, True, "athlete"
    touch(row, c.now)


async def starting_volume(db: AsyncSession, user: User, c: Clock, sport: str = cp.RUN) -> int | None:
    """The onboarding's computed value: the median weekly running minutes (riding, for a cycling plan) of the last
    4 complete weeks; None without any (the athlete picks one of coaching_plan.START_CHOICES)."""
    return cp.starting_minutes(weekly_minutes(await runs_of(db, user.id, c, sport), c.today))


# ── the calendar feed's token ───────────────────────────────────────────────

def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_feed_token(plan: CoachingPlan) -> str:
    """A new feed link (the old one stops working): 32 random bytes, stored encrypted (its owner reads the link
    again on the page) and by its SHA-256 (what a request is looked up by, as the API keys)."""
    token = secrets.token_urlsafe(32)
    plan.feed_token, plan.feed_token_hash = token, token_hash(token)
    return token


async def plan_by_feed_token(db: AsyncSession, token: str) -> CoachingPlan | None:
    if not token or len(token) > 128:
        return None
    digest = token_hash(token)
    plan = (await db.execute(select(CoachingPlan).where(CoachingPlan.feed_token_hash == digest))).scalar_one_or_none()
    if plan is None or not secrets.compare_digest(plan.feed_token_hash or "", digest):
        return None
    return plan


# ── athlete → coach ─────────────────────────────────────────────────────────

def normal_code(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def code_hash(code: str) -> str:
    return hashlib.sha256(("coaching|" + normal_code(code)).encode()).hexdigest()


async def new_invite(db: AsyncSession, athlete_id: int, now: datetime, can_edit: bool = True) -> str:
    """A code for a coach, shown once: the earlier ones not used yet stop working. `can_edit`: what the person who
    types it may do (change the plan, or only look at it: CoachingLink.can_edit)."""
    await db.execute(delete(CoachingInvite).where(CoachingInvite.athlete_id == athlete_id,
                                                  CoachingInvite.used_at.is_(None)))
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    db.add(CoachingInvite(athlete_id=athlete_id, code_hash=code_hash(code), created_at=now,
                          expires_at=now + timedelta(days=INVITE_DAYS), can_edit=can_edit))
    await db.flush()
    return f"{code[:4]}-{code[4:]}"


async def accept_invite(db: AsyncSession, coach: User, code: str, now: datetime) -> User | None:
    """The coach types the code: the link is made, the code is spent. None for a code unknown, used, expired, the
    coach's own, or of an athlete who no longer has Coaching or a plan (one answer for all: nothing is told apart)."""
    if len(normal_code(code)) != CODE_LENGTH:
        return None
    invite = (await db.execute(select(CoachingInvite).where(CoachingInvite.code_hash == code_hash(code))
                               .with_for_update())).scalar_one_or_none()
    if invite is None or invite.used_at is not None or invite.athlete_id == coach.id:
        return None
    expires = invite.expires_at if invite.expires_at.tzinfo else invite.expires_at.replace(tzinfo=timezone.utc)
    if expires <= now:
        return None
    athlete = await db.get(User, invite.athlete_id)
    if athlete is None or not features.coaching_for(athlete) or await get_plan(db, athlete.id) is None:
        return None
    invite.used_at = now
    exists = (await db.execute(select(CoachingLink).where(CoachingLink.athlete_id == athlete.id,
                                                          CoachingLink.coach_id == coach.id))).scalar_one_or_none()
    if exists is None:
        db.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id, created_at=now, can_edit=invite.can_edit))
    # a new code for a person already there changes nothing: their switch in « Partager mon plan » says it
    await db.flush()
    return athlete


async def link_of(db: AsyncSession, athlete_id: int, coach_id: int) -> CoachingLink | None:
    return (await db.execute(select(CoachingLink).where(CoachingLink.athlete_id == athlete_id,
                                                        CoachingLink.coach_id == coach_id))).scalar_one_or_none()


async def set_can_edit(db: AsyncSession, athlete_id: int, coach_id: int, on: bool) -> CoachingLink:
    """The athlete's switch for one follower: may change the plan (on), or only look at it (off). At once: the
    follower's next request reads it."""
    link = await link_of(db, athlete_id, coach_id)
    if link is None:
        raise Invalid("Cette personne ne suit plus ton plan.")
    link.can_edit = on
    await db.flush()
    return link


async def unlink(db: AsyncSession, athlete_id: int, coach_id: int) -> None:
    await db.execute(delete(CoachingLink).where(CoachingLink.athlete_id == athlete_id,
                                                CoachingLink.coach_id == coach_id))


# ── the athlete's heart rate and recovery, shown to one follower (owner, 8 Dec 2026) ──
# « Je veux voir toute ces données en fait »: the athlete decides, per person following the plan, off by default. The
# athlete's own health consent (services/health_consent) is a prerequisite: withdrawn, nothing is shown and every
# switch is cleared (erase_health_data). Removing the follower, or the follower leaving, deletes the link and the
# choice with it. docs/coaching.md › « Ce que voit la personne qui suit ton plan ».

HEALTH_REFUSED = "Donne d’abord ton accord sur tes données de santé (Réglages)."


def health_shared(link: CoachingLink | None, athlete: User) -> bool:
    """Whether the person on this link sees the athlete's heart rate and recovery: the athlete turned it on for them
    and the athlete's own health consent still holds — the consent they gave before turning it on (a consent given
    again since, to a new text, does not bring an older choice back: the switch reads off until turned on again)."""
    consented = athlete.health_consent_at
    if link is None or link.health_shared_at is None or consented is None or not health_consent.given(athlete):
        return False
    return _utc(link.health_shared_at) >= _utc(consented)


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


async def set_health_shared(db: AsyncSession, athlete: User, coach_id: int, on: bool, now: datetime) -> CoachingLink:
    """The athlete's switch for one follower: on records when (the consent's date), off clears it. Only for a person
    who follows the plan; on needs the athlete's health consent (Invalid otherwise)."""
    link = await link_of(db, athlete.id, coach_id)
    if link is None:
        raise Invalid("Cette personne ne suit plus ton plan.")
    if on and not health_consent.given(athlete):
        raise Invalid(HEALTH_REFUSED)
    if on and not health_shared(link, athlete):
        link.health_shared_at = now
    elif not on:
        link.health_shared_at = None
    await db.flush()
    return link


async def clear_health_shares(db: AsyncSession, athlete_id: int) -> None:
    """Every follower's switch off (the athlete withdrew their health consent)."""
    await db.execute(update(CoachingLink).where(CoachingLink.athlete_id == athlete_id,
                                                CoachingLink.health_shared_at.is_not(None))
                     .values(health_shared_at=None))


async def followers_of(db: AsyncSession, athlete_id: int) -> list[tuple[User, CoachingLink]]:
    """The people who follow the plan with their link (its health switch), in the order they came."""
    return [(u, link) for u, link in (await db.execute(
        select(User, CoachingLink).join(CoachingLink, CoachingLink.coach_id == User.id)
        .where(CoachingLink.athlete_id == athlete_id)
        .order_by(CoachingLink.created_at, CoachingLink.id))).all()]


async def coaches_of(db: AsyncSession, athlete_id: int) -> list[User]:
    return list((await db.execute(select(User).join(CoachingLink, CoachingLink.coach_id == User.id)
                                  .where(CoachingLink.athlete_id == athlete_id)
                                  .order_by(CoachingLink.created_at, CoachingLink.id))).scalars().all())


async def athletes_of(db: AsyncSession, coach_id: int) -> list[User]:
    """The athletes this coach follows who still have Coaching."""
    users = (await db.execute(select(User).join(CoachingLink, CoachingLink.athlete_id == User.id)
                              .where(CoachingLink.coach_id == coach_id)
                              .order_by(CoachingLink.created_at, CoachingLink.id))).scalars().all()
    return [u for u in users if features.coaching_for(u)]


# ── a person's changes to a session ─────────────────────────────────────────

def clean_minutes(value) -> int:
    try:
        return int(cp.clamp(cp.round5(float(value)), *MINUTES_RANGE))
    except (TypeError, ValueError) as e:
        raise Invalid("Indique une durée en minutes.") from e


def clean_text(value: str | None) -> str | None:
    text = " ".join((value or "").split())[:NOTE_MAX]
    return text or None


def set_done(row: CoachingSession, today: date, minutes=None) -> None:
    """« Fait », for a session without watch data (optional minutes)."""
    if row.day > today:
        raise Invalid("Cette séance est à venir.")
    row.status, row.manual = DONE, True
    if row.activity_id is None:
        row.done_minutes = clean_minutes(minutes) if str(minutes or "").strip() else row.minutes


def set_missed(row: CoachingSession, today: date) -> None:
    """« Pas faite »: the run matched to it, if any, goes back out of the plan — and is kept as « not this session »
    (`not`): the card that asks about a run that is not the session planned does not ask about it (coaching_runs)."""
    if row.day > today:
        raise Invalid("Cette séance est à venir.")
    if row.activity_id is not None:
        row.structure = {**(row.structure or {}), "not": sorted({*not_runs(row), row.activity_id})}
    row.status, row.manual, row.activity_id, row.done_minutes, row.ressenti = MISSED, True, None, None, None


def not_runs(row: CoachingSession) -> set[int]:
    """The runs said « Ce n’est pas cette séance » for this session."""
    return {v for v in (row.structure or {}).get("not") or [] if isinstance(v, int)}


def reset_status(row: CoachingSession) -> None:
    """A tick undone: the session is planned again, the next sync reads it against the day's runs."""
    row.status, row.manual, row.activity_id, row.done_minutes = PLANNED, False, None, None


def set_ressenti(row: CoachingSession, value) -> None:
    try:
        level = int(value)
    except (TypeError, ValueError) as e:
        raise Invalid("Ressenti inconnu.") from e
    if row.status != DONE or not 1 <= level <= 5:
        raise Invalid("Ressenti inconnu.")
    row.ressenti = level


def clean_pace(value: str) -> list[int]:
    """The pace chosen, in s/km: « 280 », or the « 275-285 » an AI adjustment had set and the form sends back."""
    try:
        ends = [int(x) for x in str(value).split("-")]
    except ValueError as e:
        raise Invalid("Allure inconnue.") from e
    lo, hi = cp.PACE_RANGE
    if len(ends) not in (1, 2) or not all(lo <= x <= hi for x in ends):
        raise Invalid("Allure inconnue.")
    return [min(ends), max(ends)]


def edit(row: CoachingSession, now: datetime, *, kind: str, minutes, origin: str, level: str | None = None,
         pace: str | None = None) -> None:
    """« Modifier »: the kind, the duration, the intensity and the pace; the session is pinned (a regeneration never
    rewrites it). `level`: one of the kind's (cp.levels_of), else the kind's own; None: not asked, kept. `pace`: s/km
    (clean_pace), "" for the plan's own; None: not asked. It is the session's « cible », which « Prévu », the calendar
    feed and the watch already read; never on a climb nor on a bike."""
    if row.kind == cp.RACE:
        raise Invalid("La course se modifie sur sa page.")
    if cp.is_event(row.structure):
        raise Invalid("Cette sortie est un événement : elle se modifie sur sa page.")
    if kind not in cp.EDITABLE:
        raise Invalid("Type de séance inconnu.")
    minutes = clean_minutes(minutes)
    before, bike = row.structure or {}, cp.is_bike(row.structure)
    allowed, was = cp.levels_of(kind, bike), cp.main_level(row.kind, row.structure)
    if level is not None and level not in ("1", "2", "3", "4"):
        raise Invalid("Intensité inconnue.")
    wanted = int(level) if level is not None else was if kind == row.kind else allowed[0]
    if wanted not in allowed and (kind != row.kind or wanted != was):
        wanted = allowed[0]
    if kind == cp.FOOTING and wanted == 3 and minutes > cp.STEADY_HARD_MAX:
        raise Invalid("Un effort soutenu d’une traite tient une heure au plus : raccourcis le footing, ou découpe-le "
                      "avec «\u00a0Par blocs\u00a0».")
    structure = dict(before)
    if (kind, minutes, wanted) != (row.kind, row.minutes, was):
        sport = cp.sport_of(before) if before.get("sport") else None
        structure = cp.default_structure(kind, minutes, sport, wanted if wanted in allowed else None)
        if (kind, minutes) == (row.kind, row.minutes) and before.get("climb"):  # the intensity alone: its climb stays
            structure["climb"] = before["climb"]
    if pace is not None:
        aims = {k: v for k, v in (structure.get("cible") or {}).items() if k != "pace"}
        if pace and not bike and kind != cp.HILLS:
            aims["pace"] = clean_pace(pace)
        structure = {k: v for k, v in structure.items() if k != "cible"} | ({"cible": aims} if aims else {})
    if (kind, minutes, structure) != (row.kind, row.minutes, before):
        row.kind, row.minutes, row.structure, row.origin = kind, minutes, structure, origin
        touch(row, now)
    row.pinned = True  # saved without a change: kept as it is, and nobody changed it


def change_sport(row: CoachingSession, plan: CoachingPlan, now: datetime, sport: str, *, kind: str, origin: str) -> None:
    """A run made a ride, or the other way round: the same day and duration, the content of that sport (a pace goes, it
    was the run's). The row stays the one the plan wrote, so that day is not filled again and « Séance d’origine »
    puts it back."""
    if row.kind == cp.RACE or cp.is_held(row.structure):
        raise Invalid("Cette séance ne change pas de sport ici.")
    if kind not in cp.EDITABLE:
        raise Invalid("Type de séance inconnu.")
    if row_sport(row, plan) == sport:
        return
    said = sport if sport == cp.BIKE or sport != plan_sport(plan) else None  # as `add`: a running plan's run says none
    row.kind, row.structure, row.origin = kind, cp.default_structure(kind, row.minutes, said), origin
    row.pinned = True
    touch(row, now)


def restorable(row: CoachingSession) -> bool:
    """A session of the plan's that a person changed, still on its own day: the plan can write it again."""
    return (row.origin != "auto" and row.pinned and row.status == PLANNED and row.auto_day == row.day
            and not row.form and not cp.is_event(row.structure))


def quick(row: CoachingSession, now: datetime, value: str, *, origin: str) -> None:
    """« Plus court », « Plus facile » (coaching_plan.alternates): the session changed in one tap, pinned as any
    change is; « Séance d’origine »: given back to the plan, whose next reading writes it again."""
    if row.status != PLANNED:
        raise Invalid("Cette séance ne se modifie plus.")
    if value == cp.ORIGINE:
        if not restorable(row):
            raise Invalid("Cette séance est déjà celle du plan.")
        row.origin, row.pinned = "auto", False
        row.structure = {k: v for k, v in (row.structure or {}).items() if k not in ("ai", "why")}
        touch(row, now)
        return
    new = cp.alternates(row.kind, row.minutes, row.structure).get(value)
    if new is None:
        raise Invalid("Cette séance ne peut pas être allégée davantage.")
    row.kind, row.minutes, row.structure = new
    row.origin, row.pinned = origin, True
    touch(row, now)


BUILT_KINDS = (cp.QUALITY, cp.HILLS, cp.LONG, cp.FOOTING)  # what a built session may be (a « Récup » has no block)


def _pick(value, allowed: tuple[int, ...], what: str) -> int:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError) as e:
        raise Invalid(what) from e
    if n not in allowed:
        raise Invalid(what)
    return n


def _within(value, span: tuple[int, int], what: str) -> int:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError) as e:
        raise Invalid(what) from e
    if not span[0] <= n <= span[1]:
        raise Invalid(what)
    return n


def typed_pace(text) -> int:
    """« 3:11 » (or its seconds) → 191 s/km; 0 for none."""
    text = str(text or "").strip().replace("’", ":").replace("'", ":").replace("/km", "").strip()
    if not text or text == "0":
        return 0
    minutes, _, seconds = text.partition(":")
    try:
        return int(minutes) * 60 + int(seconds or 0) if ":" in text else int(text)
    except ValueError as e:
        raise Invalid("Allure : écris-la comme 3:45.") from e


def built_part(*, level, seconds=0, metres=0, pace=0, time=0, recup=0, paces: dict | None = None) -> cp.Part:
    """One effort of a built session, checked: `seconds` of it, or `metres` — run at `pace` (s/km), or in `time`
    seconds, else at the athlete's own pace for its level (`paces`: {level: s/km}; cp.CUSTOM_PACE without) —, then
    `recup` seconds of recovery. A duration may carry a pace too."""
    level = _pick(level, cp.CUSTOM_LEVELS, "Intensité inconnue.")
    recup = _within(recup or 0, cp.CUSTOM_RECUP_S, "Récup inconnue.")
    pace = _within(pace, cp.CUSTOM_PACE_RANGE, "Allure inconnue.") if pace not in (None, "", 0, "0") else 0
    if metres not in (None, "", 0, "0"):
        metres = _within(metres, cp.CUSTOM_METRES, "Distance d’effort inconnue.")
        if time not in (None, "", 0, "0"):
            seconds = _within(time, cp.CUSTOM_EFFORT_S, "Temps d’effort inconnu.")
            pace = _within(round(seconds * 1000 / metres), cp.CUSTOM_PACE_RANGE, "Ce temps ne va pas avec cette distance.")
        else:
            per_km = pace or (paces or {}).get(level) or cp.CUSTOM_PACE[level]
            seconds = _within(round(metres * per_km / 1000), cp.CUSTOM_EFFORT_S, "Distance d’effort inconnue.")
        return cp.Part(seconds=seconds, level=level, recup=recup, metres=metres, pace=pace)
    seconds = _within(seconds, cp.CUSTOM_EFFORT_S, "Durée d’effort inconnue.")
    return cp.Part(seconds=seconds, level=level, recup=recup, pace=pace)


def built(kind, name, warm, blocs: list[cp.Bloc], pause, cool, sport: str = "") -> tuple[str, int, dict]:
    """(kind, minutes, structure) of a built session, checked: what the form and Claude (services/mcp_tools) may
    write. A pace and a distance are a run's on the flat: never a ride's, and no pace on a climb."""
    kind = str(kind or cp.QUALITY)
    if kind not in BUILT_KINDS:
        raise Invalid("Type de séance inconnu.")
    warm = _pick(warm, cp.CUSTOM_ENDS, "Échauffement inconnu.")
    cool = _pick(cool, cp.CUSTOM_ENDS, "Retour au calme inconnu.")
    pause = _within(pause, cp.CUSTOM_RECUP_S, "Récup entre les blocs inconnue.")
    if not blocs:
        raise Invalid("Ajoute au moins un bloc.")
    chains = [b.chain() for b in blocs]
    if sum(len(c) for c in chains) > cp.CUSTOM_PARTS:
        raise Invalid(f"Une séance de {cp.CUSTOM_PARTS} efforts écrits au plus.")
    for b in blocs:
        _within(b.reps, cp.CUSTOM_REPS, "Nombre de répétitions inconnu.")
    sport = str(sport or "").strip()
    typed = [p for c in chains for p in c if p.metres or p.pace]
    if typed and sport == cp.BIKE:
        raise Invalid("À vélo, un effort se compte en temps, sans allure.")
    if kind == cp.HILLS and any(p.pace for p in typed):
        raise Invalid("En côte, pas d’allure : l’effort se court à la sensation.")
    minutes, structure = cp.custom_session(name, warm, blocs, pause, cool)
    if sport in cp.SPORTS:  # « Course à pied » / « Vélo » (docs: « Le vélo »)
        structure = cp.with_sport(structure, sport)
    if not MINUTES_RANGE[0] <= minutes <= MINUTES_RANGE[1]:
        raise Invalid(f"Une séance intense de {MINUTES_RANGE[0]} min à {MINUTES_RANGE[1] // 60} h.")
    return kind, minutes, structure


def read_built(form, paces: dict | None = None) -> tuple[str, int, dict]:
    """« Construire la séance »: (kind, minutes, structure) from the builder's fields — `kind`, `name`, `warm`,
    `cool`, `pause`, and for each row i from 1 to cp.CUSTOM_PARTS `reps_i`, `effort_i`, `recup_i`, `level_i`,
    `pace_i` (a row without repetitions is left out). `effort_i`: seconds, or « m400 » for a distance; `reps_i`
    « + »: an effort chained to the row before, in the same repetition; `pace_i`: s/km, empty for the level's own.
    `paces`: the athlete's own pace by level, to size a distance without a typed pace."""
    rows: list[tuple[int, list[cp.Part]]] = []
    for i in range(1, cp.CUSTOM_PARTS + 1):
        raw = str(form.get(f"reps_{i}") or "").strip()
        if raw in ("", "0"):
            continue
        effort = str(form.get(f"effort_{i}") or "").strip()
        size = {"metres": effort[1:]} if effort.startswith("m") else {"seconds": effort}
        part = built_part(level=form.get(f"level_{i}"), recup=form.get(f"recup_{i}", 0),
                          pace=typed_pace(form.get(f"pace_{i}")), paces=paces, **size)
        if raw == "+":
            if not rows:
                raise Invalid("Le premier bloc donne le nombre de répétitions.")
            rows[-1][1].append(part)
        else:
            rows.append((_within(raw, cp.CUSTOM_REPS, "Nombre de répétitions inconnu."), [part]))
    blocs = [cp.Bloc(reps=reps, parts=tuple(parts)) if len(parts) > 1 or parts[0].metres or parts[0].pace
             else cp.Bloc(reps=reps, effort=parts[0].seconds, recup=parts[0].recup, level=parts[0].level)
             for reps, parts in rows]
    return built(form.get("kind"), form.get("name"), form.get("warm", 0), blocs, form.get("pause", 0),
                 form.get("cool", 0), str(form.get("sport") or ""))


def edit_built(row: CoachingSession, now: datetime, built: tuple[str, int, dict], *, origin: str) -> None:
    """« Construire la séance » on a session still to do: its kind, duration and blocks become the builder's; pinned
    (a regeneration never rewrites it, nor does the AI adjustment)."""
    if row.kind == cp.RACE or cp.is_held(row.structure):
        raise Invalid("Cette séance ne se construit pas ici.")
    kind, minutes, structure = built
    if "sport" not in structure:  # a builder opened before the sport was asked: the session keeps its own
        structure = cp.keep_sport(row.structure, structure)
    if (kind, minutes, structure) != (row.kind, row.minutes, row.structure):
        row.kind, row.minutes, row.structure, row.origin = kind, minutes, structure, origin
        touch(row, now)
    row.pinned = True  # saved without a change: kept as it is, and nobody changed it


def movable(row: CoachingSession, today: date) -> bool:
    """What « Déplacer » takes: a session still to do — planned, from today on — or one missed earlier this week
    (the week is the plan's unit: « two sessions this week, on the days that suit me »). Never the race."""
    if row.kind == cp.RACE or cp.is_event(row.structure):  # an event's day is the event's
        return False
    if row.status == PLANNED:
        return row.day >= today
    return row.status == MISSED and cp.monday_of(row.day) == cp.monday_of(today)


def move(rows: list[CoachingSession], row: CoachingSession, target: date, today: date, now: datetime,
         origin: str, free: frozenset[date] | set[date] = frozenset()) -> None:
    """« Déplacer »: a session still to do (`movable`) goes to **any** day from today on — whatever the days given
    when the plan was made — and is pinned there (a regeneration never rewrites it).
    - A session missed earlier this week is planned again on its new day.
    - `free`: the days that hold a run no session took. An earlier day of this week is accepted when it is one of
      them: the next reading links the run and the session (« c'était ma séance de mardi »).
    - A planned session already on the day chosen takes the day left (they swap), when that day is still to come.
    Two hard days side by side are never refused here: the days that make them are marked while the day is chosen
    (coaching_view.drop), the person decides."""
    if not movable(row, today):
        raise Invalid("Cette séance ne se déplace pas.")
    if target < today and not (target in free and cp.monday_of(target) == cp.monday_of(today)):
        raise Invalid("Choisis un jour à partir d’aujourd’hui.")
    if target == row.day:
        return
    other = next((r for r in rows if r is not row and r.day == target and r.status == PLANNED
                  and r.kind != cp.RACE and not cp.is_event(r.structure)), None)
    if other is not None and row.day >= today:
        other.day, other.pinned = row.day, True
        other.slot_min, other.slot_chosen, other.slot_flag = None, False, None  # its time is found again
        touch(other, now)
    row.day, row.pinned, row.origin = target, True, origin
    if row.status == MISSED:  # planned again: the next reading takes the day's run, or waits for the day
        row.status, row.manual = PLANNED, False
    row.slot_min, row.slot_chosen, row.slot_flag = None, False, None
    touch(row, now)


MOVE_KEPT = ("day", "pinned", "origin", "status", "manual", "slot_min", "slot_chosen", "slot_flag")


def before_move(rows: list[CoachingSession]) -> dict[int, dict]:
    """What a move may change on each session, read before it (`moved_back` puts it back)."""
    return {r.id: {f: getattr(r, f) for f in MOVE_KEPT} for r in rows}


def moved(rows: list[CoachingSession], before: dict[int, dict], row: CoachingSession, now: datetime) -> str | None:
    """« Annuler » after a move: the session moved and the one it traded its day with, as they were, sealed (nothing
    is stored; the page sends it back). None when nothing moved, or when the session is done since: put on the day of
    a run no session took, it is that run's."""
    if row.id not in before or row.status != PLANNED or before[row.id]["day"] == row.day:
        return None
    traded = [r for r in rows if r is not row and r.id in before and r.status == PLANNED
              and before[r.id]["day"] == row.day and r.day == before[row.id]["day"]]
    kept = [{"id": r.id, "seq": r.seq, **before[r.id], "day": before[r.id]["day"].isoformat()} for r in (row, *traded)]
    return encrypt_secret(json.dumps({"move": row.plan_id, "at": int(now.timestamp()), "rows": kept})).decode()


def moved_back(rows: list[CoachingSession], plan_id: int, token: str, now: datetime) -> CoachingSession:
    """« Annuler »: each session back to its day, exactly as it was — refused once one of them changed again."""
    try:
        said = json.loads(decrypt_secret(token.encode(), ttl=UNDO_S))
    except (InvalidToken, ValueError):
        said = {}
    by_id = {r.id: r for r in rows}
    kept = said.get("rows") or []
    if said.get("move") != plan_id or not kept or any(
            k["id"] not in by_id or by_id[k["id"]].seq != k["seq"] or by_id[k["id"]].status != PLANNED for k in kept):
        raise Invalid("Ce déplacement ne s’annule plus.")
    for k in kept:
        row = by_id[k["id"]]
        for f in MOVE_KEPT:
            setattr(row, f, date.fromisoformat(k[f]) if f == "day" else k[f])
        touch(row, now)
    return by_id[kept[0]["id"]]


UNDO_S = 600  # a page left open: « Annuler » is no longer taken after ten minutes
DEBRIEF_DAYS = 7  # (H) a session done waits for its ressenti for a week; older ones are no longer asked


def awaiting_debrief(rows: list[CoachingSession], today: date) -> list[CoachingSession]:
    """The sessions done in the last DEBRIEF_DAYS days whose ressenti is not said yet, the most recent first: what
    the calendar asks about first, and what a notification may count (nothing is sent from here)."""
    since = today - timedelta(days=DEBRIEF_DAYS)
    waiting = [r for r in rows if r.status == DONE and r.ressenti is None and since <= r.day <= today]
    return sorted(waiting, key=lambda r: (r.day, r.id or 0), reverse=True)


def choose_slot(state: "State", row: CoachingSession) -> None:
    """« Autre créneau »: the athlete's tap — the next free time of the session's day; that time is then theirs
    (kept whatever the calendar says later)."""
    c = state.clock
    if state.agenda is None or row.status != PLANNED or row.day < c.today or row.kind == cp.RACE:
        raise Invalid("Pas d’autre créneau pour cette séance.")
    local = c.now.astimezone(c.zone)
    start = ag.next_slot(row, state.agenda, state.plan, c.today, local.hour * 60 + local.minute, state.usual)
    if start is None:
        raise Invalid("Pas d’autre créneau libre ce jour-là.")
    row.slot_min, row.slot_chosen, row.slot_flag = start, True, None
    touch(row, c.now)


def add(db: AsyncSession, plan: CoachingPlan, day: date, today: date, now: datetime, *, kind: str, minutes,
        origin: str, built: tuple[str, int, dict] | None = None, sport: str | None = None) -> CoachingSession:
    """A session added on a day from today on: a kind and a duration, or a built one (`built`: read_built's).
    `sport`: « course » or « velo » (a ride added to a running plan); None: the plan's. A session of the other sport
    says so in its structure, and so does every ride."""
    if day < today:
        raise Invalid("Choisis un jour à partir d’aujourd’hui.")
    mine = plan_sport(plan)
    if built is not None:
        kind, minutes, structure = built
        sport = cp.sport_of(structure, sport if sport in cp.SPORTS else mine)
    else:
        if kind not in cp.EDITABLE:
            raise Invalid("Type de séance inconnu.")
        minutes = clean_minutes(minutes)
        sport = sport if sport in cp.SPORTS else mine
        structure = cp.default_structure(kind, minutes)
    if sport == cp.BIKE or sport != mine:
        structure = cp.with_sport(structure, sport) if built is not None else cp.default_structure(kind, minutes, sport)
    row = CoachingSession(plan_id=plan.id, user_id=plan.user_id, day=day, auto_day=None, kind=kind, minutes=minutes,
                          structure=structure, status=PLANNED, origin=origin, pinned=True,
                          manual=False, seq=0, updated_at=now)
    db.add(row)
    return row


async def remove(db: AsyncSession, row: CoachingSession, today: date, now: datetime) -> None:
    """A coach removes a session: a generated one still to come stays as a cancelled row (so that the regeneration
    does not make it again; the calendar feed leaves it out), any other is deleted."""
    if row.auto_day is not None and row.auto_day >= today:
        row.status, row.pinned, row.activity_id, row.done_minutes = CANCELLED, True, None, None
        touch(row, now)
    else:
        await db.delete(row)
