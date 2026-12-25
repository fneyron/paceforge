"""The plan's threshold pace corrected by the athlete for a while (docs/coaching.md › « L'allure corrigée »).

The paces of the sessions come from the athlete's critical speed, estimated on their last 16 weeks (coaching_pace).
After weeks almost without running, that estimate is behind: the athlete, or the assistant they linked (docs/mcp.md),
says the threshold pace to train at until a day. Kept with the plan (coaching_plans.fixed, under « pace »), it moves
every pace of the sessions, on the page and on the watch, then ends by itself. It never enters what reads the
runner's level (Santé, the race predictions, how a run done is read): those stay on the runs.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.models.coaching import CoachingPlan
from app.services import coaching_pace as pace

KEY = "pace"
RANGE = (160, 600)  # choix pratique: seconds per km, 2:40 to 10:00
DEFAULT_DAYS, MAX_DAYS = 28, 112  # choix pratique: four weeks unless said, 16 at most (the estimate's own window)
D_PRIME = 136.0  # m, without an estimate of the athlete's own: the mean of Smyth & Muniz-Pumares 2020 (coaching_pace)


def said(fixed: dict | None, today: date) -> tuple[int, date] | None:
    """(the threshold pace in s/km, the last day it holds) while it holds."""
    one = (fixed or {}).get(KEY)
    try:
        at, until = int(one["threshold"]), date.fromisoformat(one["until"])  # type: ignore[index]
    except (KeyError, TypeError, ValueError):
        return None
    return (at, until) if RANGE[0] <= at <= RANGE[1] and today <= until else None


def put(plan: CoachingPlan, threshold: int | None, until: date | None = None) -> None:
    rest = {k: v for k, v in (plan.fixed or {}).items() if k != KEY}
    if threshold is not None and until is not None:
        rest[KEY] = {"threshold": threshold, "until": until.isoformat()}
    plan.fixed = rest or None


def last_day(today: date, days: int) -> date:
    return today + timedelta(days=days)


def corrected(found: pace.Critical | None, fixed: dict | None, today: date) -> pace.Critical | None:
    """`found`, or the critical speed whose threshold band (coaching_pace.THRESHOLD) has the pace said in its middle."""
    now = said(fixed, today)
    if now is None:
        return found
    speed = 1000 / now[0] / (sum(pace.THRESHOLD) / 2)
    return pace.Critical(speed, found.d_prime if found else D_PRIME, found.points if found else (),
                         found.runs if found else 0)


async def for_athlete(db, user_id: int, today: date, *, streams: bool = True) -> pace.Critical | None:
    """The critical speed the plan's paces read: the athlete's estimate, corrected while they say so."""
    found = await pace.for_athlete(db, user_id, today, streams=streams)
    fixed = (await db.execute(select(CoachingPlan.fixed).where(CoachingPlan.user_id == user_id))).scalar_one_or_none()
    return corrected(found, fixed, today)
