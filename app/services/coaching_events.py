"""Coaching: the events the athlete comes to (docs/evenements.md), read for the plan (which writes its weeks around
them: coaching_around) and for the calendar feed (coaching_ics). Only « Je viens » counts for the plan; the feed also
says « Peut-être ». Nothing of the other members is read."""
from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.models.event import Event, EventMember
from app.models.route import Route
from app.services import coaching_plan as cp
from app.services import race_prep as rp

PACE_WEEKS = 8  # choix pratique: the athlete's usual speed is read on their last 8 weeks
PACE_MIN_RUNS = 4  # choix pratique: fewer runs say nothing of a usual speed
PACE_MIN_MINUTES = 20
MINUTES_RANGE = (30, 600)  # choix pratique, as coaching.MINUTES_RANGE at the top
# one km more for so many metres of climb: the race pages' « km-effort » on foot, BIKE_CLIMB_H against BIKE_KMH by bike
CLIMB_PER_KM = {cp.RUN: 100.0, cp.BIKE: cp.BIKE_CLIMB_H / cp.BIKE_KMH}


def usual_speed(sessions: list, sport: str, today: date) -> float | None:
    """The athlete's median speed over the last PACE_WEEKS weeks (km an hour, the climb counted as distance); None
    under PACE_MIN_RUNS outings."""
    since = today - timedelta(weeks=PACE_WEEKS)
    speeds = [60 * (s.km + (s.dplus or 0) / CLIMB_PER_KM[sport]) / s.minutes for s in sessions
              if since <= s.day <= today and s.km and s.minutes >= PACE_MIN_MINUTES]
    return statistics.median(speeds) if len(speeds) >= PACE_MIN_RUNS else None


def expected_minutes(km: float | None, climb: float | None, sport: str, speed: float | None) -> int | None:
    """An outing's expected time: its distance and climb at the athlete's usual speed, else the rough guess a race
    without a prediction gets (race_prep.expected_s, coaching.bike_expected_s); None without a distance."""
    if not km or km <= 0:
        return None
    if speed:
        minutes = 60 * (km + (climb or 0) / CLIMB_PER_KM[sport]) / speed
    elif sport == cp.BIKE:
        minutes = 60 * (km / cp.BIKE_KMH + (climb or 0) / cp.BIKE_CLIMB_H)
    else:
        seconds = rp.expected_s(SimpleNamespace(total_distance_km=km, total_elevation_gain=climb or 0,
                                                sport_type="run", target_time_s=None))
        minutes = (seconds or 0) / 60
    if not minutes:
        return None
    # to the quarter of an hour, as the race time: a usual speed that moves a little never rewrites a week
    return int(cp.clamp(cp.RACE_TIME_STEP * round(minutes / cp.RACE_TIME_STEP), *MINUTES_RANGE))


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


async def _rows(db: AsyncSession, user_id: int, first: date, answers: tuple[str, ...]) -> list:
    """(event, the person's own answer, the race chosen for it) from `first` on, the cancelled ones left out."""
    return list((await db.execute(
        select(Event, EventMember, Route).join(EventMember, EventMember.event_id == Event.id)
        .outerjoin(Route, Route.id == Event.route_id)
        .options(load_only(Route.id, Route.sport_type, Route.total_distance_km, Route.total_elevation_gain))
        .where(EventMember.user_id == user_id, EventMember.answer.in_(answers), Event.cancelled_at.is_(None),
               func.coalesce(Event.ends_on, Event.starts_on) >= first)
        .order_by(Event.starts_on, Event.start_min, Event.id))).all())


def _measures(event: Event, route: Route | None) -> tuple[float | None, float | None, str | None]:
    """(km, climb, sport) of an event: its own, else its race's; the sport only when a race says it."""
    km = event.distance_km if event.distance_km is not None else (route.total_distance_km if route else None)
    climb = event.climb_m if event.climb_m is not None else (route.total_elevation_gain if route else None)
    sport = (cp.BIKE if rp.sport(route) == "bike" else cp.RUN) if route is not None else None
    return km, climb, sport


def _on_the_way(routes: list, created: dict[int, datetime | None], acts: dict[str, list], c, since: date,
                goal: cp.Goal, start: date | None, taken: set[int],
                held: set[date]) -> list[tuple[cp.Occasion, int | None]]:
    """The athlete's dated races (« Mes courses ») the plan meets before its own: (occasion, start minute). One a
    day, the last made. `start`: the plan's week 0, a race before it is behind the plan. `taken`: the Routes an
    accepted event already stands for; `held`: the days of an accepted race. A race behind with outings recorded but
    none that day was not run: nothing to recover from."""
    out: dict[date, tuple[cp.Occasion, int | None]] = {}
    ran: dict[date, float] = {}
    for a in (a for some in acts.values() for a in some):
        ran[a.day] = ran.get(a.day, 0) + a.minutes
    since = max(since, start or since)
    for route in sorted(routes, key=lambda r: r.id):
        day, kind = rp.race_day(route), rp.sport(route)
        if (day is None or day < since or kind not in ("foot", "bike", "tri") or route.id == goal.route_id
                or route.id in taken or day in held or (goal.race_day is not None and day >= goal.race_day)):
            continue
        if day < c.today - timedelta(days=1) and ran and day not in ran:
            continue
        mine = cp.BIKE if kind == "bike" else cp.RUN
        aimed = getattr(route, "target_time_s", None)
        if kind == "tri" and not aimed:  # by its format: the total distance says nothing at one speed
            aimed = rp.expected_s(route)
        minutes = int(cp.clamp(round(aimed / 60), *MINUTES_RANGE)) if aimed else expected_minutes(
            route.total_distance_km, route.total_elevation_gain, mine, usual_speed(acts.get(mine, []), mine, c.today))
        if day < c.today and day in ran:  # behind: what it really took
            minutes = int(cp.clamp(round(ran[day]), *MINUTES_RANGE))
        made = created.get(route.id)
        known = _utc(made).astimezone(c.zone).date() if made else day
        at = None if route.start_hour is None else 60 * route.start_hour + (route.start_minute or 0)
        out[day] = (cp.Occasion(-route.id, cp.OCCASION_RACE, day, known, minutes, None, mine, route.id,
                                route.name or ""), at)
    return list(out.values())


async def occasions(db: AsyncSession, user_id: int, acts: dict[str, list], sport: str, c,
                    since: date, goal: cp.Goal = cp.Goal(),
                    start: date | None = None) -> tuple[tuple[cp.Occasion, ...], dict[int, int | None]]:
    """What the plan is written around — the events the athlete comes to, and their own dated races before the plan's
    (`goal`) — and each one's hour. From the week of `since` on, and as far behind as a race still lightens the week
    before it. `acts`: the athlete's outings by sport; `sport`: the plan's; `c`: their clock."""
    from app.services.coaching_around import EASE_REACH

    out, starts = [], {}
    first = cp.monday_of(since) - timedelta(days=7 + EASE_REACH)
    taken, held = set(), set()
    for event, member, route in await _rows(db, user_id, first, ("oui",)):
        km, climb, said = _measures(event, route)
        stay = event.kind == "stage"
        mine = said or sport
        minutes = None if stay else expected_minutes(km, climb, mine, usual_speed(acts.get(mine, []), mine, c.today))
        known = _utc(member.answered_at or member.created_at).astimezone(c.zone).date()
        out.append(cp.Occasion(event.id, event.kind, event.starts_on, known, minutes, event.ends_on, said,
                               name=event.title))
        starts[event.id] = event.start_min
        if route is not None:
            taken.add(route.id)
        if event.kind == cp.OCCASION_RACE:
            held.add(event.starts_on)
    routes = [r for r in await rp.load_races(db, user_id, c.today) if (rp.race_day(r) or first) >= first]
    if routes:
        created: dict[int, datetime | None] = {i: at for i, at in (await db.execute(
            select(Route.id, Route.created_at).where(Route.id.in_([r.id for r in routes])))).all()}
        for o, at in _on_the_way(routes, created, acts, c, first, goal, start, taken, held):
            out.append(o)
            starts[o.event] = at
    return tuple(out), starts


async def for_feed(db: AsyncSession, user_id: int, since: date) -> list[dict]:
    """The events the calendar feed carries: those the person comes to, and « Peut-être » said so."""
    out = []
    for event, member, route in await _rows(db, user_id, since, ("oui", "peutetre")):
        km, climb, sport = _measures(event, route)
        changed = max(_utc(m) for m in (event.updated_at, event.created_at, member.answered_at, member.created_at)
                      if m is not None)
        out.append({"event": event, "maybe": member.answer == "peutetre", "changed": changed,
                    "minutes": None if event.kind == "stage" else expected_minutes(km, climb, sport or cp.RUN, None)})
    return out
