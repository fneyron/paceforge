"""« Séance du jour » sent by the server each morning (owner, 2026-12-21: « Notification du matin à jour. « Séance du
jour » annonce la séance telle que le plan l'a ajustée le matin même, et plus celle de votre dernière ouverture de
l'app. vas y »).

Until then the phone scheduled the 7:30 notification itself for a week (mobile/src/reminders.ts), with the session as
the plan held it when the app was last opened: a session lightened that morning (« Adapter mes séances à ma forme »),
moved by the calendar or regenerated was announced as it no longer was. Now, every ten minutes (beat:
paceforge.push_morning), each athlete with a plan and a phone that takes it by push (push_tokens.morning, sent by the
app since this change; an older build keeps its own) gets, from the hour they chose (7:30 by default), the plan read again as its page
would (coaching.sync) and today's session as it then stands. With the form option on, the night is waited for (it
reaches Santé when the watch syncs) for WAIT, so the session is the one the morning settled. Once a day at
most (coaching_plans.morning_push_on); nothing on a rest day, nor once the session is done or marked « Pas faite »;
nothing past LATE (a round that was down does not announce the morning's session at lunch).

Nothing about health in it, as in the calendar feed: the session as the plan now holds it, said with its content
(coaching_today.announce; a lightened one reads « Footing de 40 min. Facile : … »; why stays on the athlete's page).
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select

from app.models.coaching import CoachingPlan, CoachingSession
from app.models.push import PushToken
from app.models.user import User

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# the hour is the athlete's (Réglages › Notifications: services/notifications.morning_at, 7:30 unless they chose), then:
WAIT = timedelta(minutes=90)  # choix pratique: with the form option on, the night is waited for that long, no longer
LATE = timedelta(minutes=210)  # choix pratique: past it, the morning's announcement is not sent
TITLE = "Séance du jour"


async def morning(db: AsyncSession, plan: CoachingPlan, user: User, now: datetime | None = None) -> int:
    """One athlete's morning: how many phones « Séance du jour » was sent to (0: not yet, not today, or nothing to
    announce). Commits."""
    from app import features
    from app.services import coaching as co
    from app.services import coaching_plan as cp
    from app.services import coaching_today as ct
    from app.services import notifications, push_ressenti, rappels, strength

    now = now or datetime.now(UTC)
    at = notifications.morning_at(user)
    if at is None or not features.coaching_for(user):
        return 0
    c = await co.clock(db, user, now)
    since = c.now - datetime.combine(c.today, at, c.zone)
    if plan.morning_push_on == c.today or not timedelta(0) <= since < LATE:
        return 0
    tokens = (await db.scalars(select(PushToken).where(PushToken.user_id == user.id,
                                                      PushToken.morning.is_(True)))).all()
    if not tokens:
        return 0
    state = await co.sync(db, plan, user, c.now)  # the morning's reading: matched runs, the form, the calendar
    if co.form_on(plan, user) and since < WAIT and not _night_seen(plan, c.today):
        await db.commit()  # the night has not reached Santé yet: asked again at the next round
        return 0
    plan.morning_push_on = c.today  # decided for today, sent or not: never twice
    row = await _today(db, plan.id, c.today)
    gym = strength.of_state(state).get(c.today)
    extra = f" Et {strength.words(gym)[0].lower()}{strength.words(gym)[1:]}." if gym and gym.status == strength.PLANNED else ""
    await db.commit()
    if row is None or (row.kind == cp.RACE and await rappels.race_today(db, user.id, c.today)):
        return 0  # the morning of a race is said once, by « C'est le grand jour » (services/rappels)
    return await push_ressenti.deliver(db, [t.token for t in tokens], TITLE, ct.announce(row) + extra,
                                       ct.day_href(c.today), ttl=int((LATE - since).total_seconds()))


def _night_seen(plan: CoachingPlan, today: date) -> bool:
    state = plan.form_state or {}
    return state.get("day") == today.isoformat() and bool(state.get("seen"))


async def _today(db: AsyncSession, plan_id: int, today: date) -> CoachingSession | None:
    """Today's session still to do (the first of a day with two); None on a rest day or once it is done or missed."""
    return await db.scalar(select(CoachingSession).where(
        CoachingSession.plan_id == plan_id, CoachingSession.day == today, CoachingSession.status == "planned")
        .order_by(CoachingSession.id).limit(1))


async def run(db: AsyncSession, now: datetime | None = None) -> int:
    """The round: every plan whose athlete has a phone taking it by push; one commit each, a failure never stops the
    others. How many phones it was sent to."""
    ids = (await db.execute(
        select(CoachingPlan.id, CoachingPlan.user_id)
        .join(PushToken, PushToken.user_id == CoachingPlan.user_id)
        .where(PushToken.morning.is_(True)).distinct().order_by(CoachingPlan.id))).all()
    sent = 0
    for plan_id, user_id in ids:
        try:
            user = await db.get(User, user_id)
            plan = await db.get(CoachingPlan, plan_id)
            if user is None or plan is None:
                continue
            sent += await morning(db, plan, user, now)
        except Exception:
            await db.rollback()
            logger.exception("Push: « Séance du jour » failed for user %d", user_id)
    return sent
