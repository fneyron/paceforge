"""The reminders that run after the athlete (owner, 2026-12-26: « Met des rappels pour les courses entraînement etc
dans l'application », « Il faut que ce soit fun », « Et harceler un peu le user pour qu'il fasse sa séance »).

« Séance du jour » says the session in the morning (services/push_matin). Here, every ten minutes (tasks/push ›
notifications_eve), for each athlete with a phone:

- the session of the day still to do is asked for twice at most. First the coach rings (services/coach_call), BEFORE
  the session (owner, 2026-12-26: « Il faut avant les séances l'appel non ? »; a prompt works when it comes at the
  moment one can act on it, not after: Nahum-Shani 2018, just-in-time interventions; Gollwitzer & Sheeran 2006, the
  plan tied to a moment): BEFORE_SLOT ahead of the time the agenda gave it; without a time, at the start of the moment
  the athlete trains (CALL_AT: midday for who runs at lunch, else the end of the afternoon), never before EARLY. Then
  once more in words, after it: an hour after the session should be over, NUDGE_2 without a time, never past
  NUDGE_END. Not a race nor an event the athlete goes to; not once done, moved or marked « Pas faite ». The call
  always names the way out (move it): a reminder is not an order to train tired.
- it gives up by itself: after GIVE_UP sessions in a row left undone, one goodbye, then nothing until a session is done
  again (a reminder nobody answers is noise; the goodbye at most once every GIVE_UP_EVERY).
- a race of « Mes courses »: a week before and the evening before (the evening hours of the events), and the morning
  of the day. The eve's words follow the race page: a bad night before a race is usual (Lastella 2014, Juliff 2015).

No row in Réglages for them (owner, 24 Dec 2026, « tu trouve ça optimal? »): they go with « Séance du jour », and
« Jamais » there stops them all. Each is a row of `notifications` (never told twice), by push only, never by mail.
Nothing about health in any of them. The words are picked from a few, the same ones for a given athlete and day.
"""
from __future__ import annotations

import logging
import random
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select

from app.models.coaching import CoachingPlan, CoachingSession
from app.models.notification import Notification
from app.models.push import PushToken
from app.models.user import User
from app.services import events as ev
from app.services import notifications as nt
from app.services.timezones import athlete_zone

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

NUDGE_1, NUDGE_2 = time(17, 30), time(20, 0)  # choix pratique: after work, then before the evening is over
EARLY = time(8, 0)  # the night ends: no call before
BEFORE_SLOT = timedelta(minutes=30)  # choix pratique: the coach rings that long before the session's time
MIDDAY_CALL = time(11, 30)  # choix pratique: before lunch, for who runs then
NUDGE_END = time(21, 30)  # choix pratique: nothing later (the night starts at 22:00)
OPEN = timedelta(minutes=60)  # a round that was down does not say it an hour late
AFTER_SLOT = timedelta(minutes=60)  # the session has a time in the agenda: asked for an hour after it should be over
BETWEEN = timedelta(minutes=90)  # the words after, that long after the call at least
GIVE_UP = 3  # sessions in a row left undone: the reminders stop by themselves
GIVE_UP_EVERY = timedelta(days=14)
RACE_WEEK = 7
RACE_MORNING = time(6, 30)  # choix pratique; two hours before the start when the race has one, EARLIEST at the soonest
EARLIEST, MORNING_END = time(4, 0), time(10, 0)
NAME_MAX = 60

# {s}: the session, « Footing 45 min »
FIRST = (
    ("Ta séance t’attend 👀", "{s} : elle ne va pas se faire toute seule."),
    ("Toc toc 👟", "{s} est toujours au programme. On y va ?"),
    ("Le canapé peut attendre 🛋️", "{s} aujourd’hui. Lui, il sera encore là en rentrant."),
    ("On ne t’a pas oublié 😇", "{s} : le plus dur, c’est de sortir. Après, ça roule."),
)
CALL = ("📞 Ton coach t’appelle", "{s} : décroche, il a deux mots à te dire. Tu peux aussi la déplacer.")
GOODBYE = ("Bon, j’arrête de t’embêter 💔",
           "Trois séances sans nouvelles : je me tais. Ton plan t’attend, reviens quand tu veux.")
WEEK_BEFORE = (
    "Dans une semaine, c’est toi sur la ligne. On lève le pied : le plus dur est fait.",
    "Plus que sept dodos. Le travail est fait, maintenant on fait du jus.",
)
EVE = (
    "Prépare ton sac ce soir. Et si tu dors mal, pas de panique : la veille, c’est normal.",
    "Dossard, chaussures, ravito : tout près de la porte. Mal dormir la veille ne change rien, promis.",
)
RACE_DAY = (
    "Pars tranquille, finis fort. On est avec toi !",
    "Tout est prêt, toi aussi. Profite de chaque kilomètre !",
)


def _pick[T](words: tuple[T, ...], *seed: object) -> T:
    return random.Random(":".join(str(x) for x in seed)).choice(words)  # noqa: S311 (words, not secrets)


def _local(day: date, at: time, zone) -> datetime:
    return datetime.combine(day, at, zone)


# ── the session of the day ──────────────────────────────────────────────────

def nudge_times(row: CoachingSession, day: date, zone, midday: bool = False) -> list[datetime]:
    """When this session is asked for, on the athlete's clock: the coach's call before it, then the words after it;
    none past NUDGE_END. `midday`: without a time in the agenda, the athlete is one who runs at lunch."""
    end = _local(day, NUDGE_END, zone)
    if row.slot_min is not None:
        start = _local(day, time(0), zone) + timedelta(minutes=row.slot_min)
        call = max(_local(day, EARLY, zone), start - BEFORE_SLOT)
        after = max(_local(day, NUDGE_1, zone), start + timedelta(minutes=row.minutes) + AFTER_SLOT)
    else:
        call, after = _local(day, MIDDAY_CALL if midday else NUDGE_1, zone), _local(day, NUDGE_2, zone)
    return [t for t in (call, max(after, call + BETWEEN)) if t <= end]


async def _at_midday(db: AsyncSession, plan: CoachingPlan, user: User, c) -> bool:
    """The athlete runs at lunch: the only moment they gave, or the one their last weeks' runs start at most."""
    from app.services import coaching as co
    from app.services import coaching_agenda as ag
    from app.services import coaching_slots as cs

    chosen = ag.moments_of(plan)
    if cs.MIDDAY not in chosen:
        return False
    if chosen == (cs.MIDDAY,):
        return True
    runs = (await co.activities_of(db, user.id, c))[co.plan_sport(plan)]
    return ag.usual_moment(runs, c.today) == cs.MIDDAY


def _nagged(row: CoachingSession) -> bool:
    from app.services import coaching_plan as cp

    return row.kind != cp.RACE and not cp.is_event(row.structure)


async def _gave_up(db: AsyncSession, plan_id: int, today: date) -> bool:
    """The last GIVE_UP sessions before today were all left undone."""
    past = (await db.scalars(
        select(CoachingSession.status).where(CoachingSession.plan_id == plan_id, CoachingSession.day < today,
                                             CoachingSession.status.in_(("planned", "done", "missed")))
        .order_by(CoachingSession.day.desc(), CoachingSession.id.desc()).limit(GIVE_UP))).all()
    return len(past) == GIVE_UP and "done" not in past


async def _told(db: AsyncSession, user_id: int, key: str) -> bool:
    return await db.scalar(select(Notification.id).where(Notification.user_id == user_id, Notification.key == key)
                           .limit(1)) is not None


async def session(db: AsyncSession, plan: CoachingPlan, user: User, now: datetime) -> bool:
    """One athlete's session of the day, asked for again when its moment has come; whether something was written."""
    from app import features
    from app.services import coach_call
    from app.services import coaching as co
    from app.services import coaching_today as ct
    from app.services import coaching_view as cv
    from app.services import push_matin
    from app.services.viz import hm

    if not features.coaching_for(user):
        return False
    c = await co.clock(db, user, now)
    row = await push_matin._today(db, plan.id, c.today)
    if row is None or not _nagged(row):
        return False
    # who runs at lunch is only looked for when it matters: in the hour a midday call would leave
    lunch = _local(c.today, MIDDAY_CALL, c.zone)
    midday = row.slot_min is None and lunch <= c.now < lunch + OPEN and await _at_midday(db, plan, user, c)
    due = [n for n, t in enumerate(nudge_times(row, c.today, c.zone, midday), 1) if t <= c.now < t + OPEN]
    if not due:
        return False
    key = f"relance:{c.today.isoformat()}:{due[-1]}"
    if await _told(db, user.id, key):
        return False
    await co.sync(db, plan, user, c.now)  # the run may have come in since the morning: read as the page would
    row = await push_matin._today(db, plan.id, c.today)
    if row is None or not _nagged(row):
        return False
    if await _gave_up(db, plan.id, c.today):
        return await nt.add(db, user, nt.SESSION, "relances-pause", *GOODBYE, ct.day_href(c.today),
                            every=GIVE_UP_EVERY, now=now)
    said = f"{cv.session_name(row)} {hm(row.minutes)}"
    if due[-1] == 1:  # first the coach rings, before the session (services/coach_call), and one answers him
        return await nt.add(db, user, nt.SESSION, key, CALL[0], CALL[1].format(s=said), coach_call.PATH, now=now)
    title, body = _pick(FIRST, user.id, c.today, 1)
    return await nt.add(db, user, nt.SESSION, key, title, body.format(s=said), ct.day_href(c.today), now=now)


# ── the races ───────────────────────────────────────────────────────────────

def race_path(route_id: int) -> str:
    return f"/simulator/routes/{route_id}"


def _start(route) -> time | None:
    if route.start_hour is None or not 0 <= route.start_hour <= 23:
        return None
    return time(route.start_hour, route.start_minute if route.start_minute and 0 <= route.start_minute <= 59 else 0)


def race_morning(route, day: date, zone) -> datetime:
    """When « C'est le grand jour » leaves: RACE_MORNING, or two hours before an earlier start (EARLIEST at the
    soonest)."""
    at, start = _local(day, RACE_MORNING, zone), _start(route)
    if start is not None:
        at = min(at, max(_local(day, EARLIEST, zone), _local(day, start, zone) - timedelta(hours=2)))
    return at


def _race_words(route, days: int, user_id: int) -> tuple[str, str] | None:
    name = (route.name or "Ta course").strip()[:NAME_MAX]
    start = _start(route)
    if days == RACE_WEEK:
        return f"J-7 : {name} 🏁", _pick(WEEK_BEFORE, user_id, route.id, days)
    if days == 1:
        at = f"Départ à {ev.clock_time(start.hour * 60 + start.minute)}. " if start else ""
        return f"C’est demain : {name} 🎒", at + _pick(EVE, user_id, route.id, days)
    if days == 0:
        return f"C’est le grand jour 🔥 {name}", _pick(RACE_DAY, user_id, route.id, days)
    return None


async def races(db: AsyncSession, user: User, now: datetime) -> int:
    """One athlete's races to come: J-7 and the eve in the evening, the day itself in the morning; how many rows."""
    from app.services import race_prep

    zone = athlete_zone(user)
    local = now.astimezone(zone)
    today = local.date()
    count = 0
    for route in await race_prep.load_races(db, user.id, today):
        day = race_prep.race_day(route)
        if day is None:
            continue
        days = (day - today).days
        if days in (RACE_WEEK, 1):
            ok = nt.EVE_FROM <= local.time() < nt.EVE_TO
        elif days == 0:
            at = race_morning(route, today, zone)
            ok = at <= local < min(at + timedelta(hours=2), _local(today, MORNING_END, zone))
        else:
            continue
        words = _race_words(route, days, user.id)
        if ok and words:
            count += await nt.add(db, user, nt.RACE, f"course:{route.id}:{route.race_date}:{days}", *words,
                                  race_path(route.id), urgent=days == 0, now=now)
    return count


async def race_today(db: AsyncSession, user_id: int, today: date) -> bool:
    """Whether a race of « Mes courses » is today: its morning is said here, not by « Séance du jour »."""
    from app.services import race_prep

    return any(race_prep.race_day(r) == today for r in await race_prep.load_races(db, user_id, today))


# ── the round ───────────────────────────────────────────────────────────────

def _worth(local: time) -> bool:
    """The hours anything here can leave at: from the morning of a race (the coach's call follows the session's
    time, any hour of the day) to the night."""
    return EARLIEST <= local < nt.QUIET_FROM


async def run(db: AsyncSession, now: datetime | None = None) -> int:
    """Every athlete with a phone; one commit each, a failure never stops the others. How many rows were written."""
    now = now or datetime.now(UTC)
    ids = (await db.scalars(select(PushToken.user_id).distinct().order_by(PushToken.user_id))).all()
    count = 0
    for user_id in ids:
        try:
            user = await db.get(User, user_id)
            if user is None or not nt.wants(user, nt.SESSION) or not _worth(now.astimezone(athlete_zone(user)).time()):
                continue
            count += await races(db, user, now)
            plan = await db.scalar(select(CoachingPlan).where(CoachingPlan.user_id == user_id))
            if plan is not None:
                count += await session(db, plan, user, now)
            await db.commit()
        except Exception:
            await db.rollback()
            logger.exception("Rappels: the round failed for user %d", user_id)
    return count
