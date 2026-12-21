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


async def occasions(db: AsyncSession, user_id: int, acts: dict[str, list], sport: str, c,
                    since: date) -> tuple[tuple[cp.Occasion, ...], dict[int, int | None]]:
    """The events the plan is written around, from the week of `since` on (and the day before it), and each one's
    hour. `acts`: the athlete's outings by sport; `sport`: the plan's; `c`: their clock."""
    out, starts = [], {}
    for event, member, route in await _rows(db, user_id, cp.monday_of(since) - timedelta(days=1), ("oui",)):
        km, climb, said = _measures(event, route)
        stay = event.kind == "stage"
        mine = said or sport
        minutes = None if stay else expected_minutes(km, climb, mine, usual_speed(acts.get(mine, []), mine, c.today))
        known = _utc(member.answered_at or member.created_at).astimezone(c.zone).date()
        out.append(cp.Occasion(event.id, event.kind, event.starts_on, known, minutes, event.ends_on, said))
        starts[event.id] = event.start_min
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
