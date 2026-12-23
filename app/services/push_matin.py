"""« Séance du jour » sent by the server each morning (owner, 2026-12-21: « Notification du matin à jour. « Séance du
jour » annonce la séance telle que le plan l'a ajustée le matin même, et plus celle de votre dernière ouverture de
l'app. vas y »).

Until then the phone scheduled the 7:30 notification itself for a week (mobile/src/reminders.ts), with the session as
the plan held it when the app was last opened: a session lightened that morning (« Adapter mes séances à ma forme »),
moved by the calendar or regenerated was announced as it no longer was. Now, every ten minutes (beat:
paceforge.push_morning), each athlete with a plan and a phone that takes it by push (push_tokens.morning, sent by the
app since this change; an older build keeps its own) gets, from 7:30 on their clock, the plan read again as its page
would (coaching.sync) and today's session as it then stands. With the form option on, the night is waited for (it
reaches Santé when the watch syncs) until WAIT_UNTIL, so the session is the one the morning settled. Once a day at
most (coaching_plans.morning_push_on); nothing on a rest day, nor once the session is done or marked « Pas faite »;
nothing past LATEST (a round that was down does not announce the morning's session at lunch).

Nothing about health in it, as in the calendar feed: the session as the plan now holds it, said with its content
(coaching_today.announce; a lightened one reads « Footing de 40 min. Facile : … »; why stays on the athlete's page).
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime, time
from typing import TYPE_CHECKING

from sqlalchemy import delete, select

from app.models.coaching import CoachingPlan, CoachingSession
from app.models.push import PushToken
from app.models.user import User

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

AT = time(7, 30)  # as the phone's own reminder did (mobile/src/reminders.ts › MORNING)
WAIT_UNTIL = time(9, 0)  # choix pratique: with the form option on, the night is waited for until then, no longer
LATEST = time(11, 0)  # choix pratique: past it, the morning's announcement is not sent
TITLE = "Séance du jour"


def _local(now: datetime, zone) -> time:
    return now.astimezone(zone).time()


async def morning(db: AsyncSession, plan: CoachingPlan, user: User, now: datetime | None = None) -> int:
    """One athlete's morning: how many phones « Séance du jour » was sent to (0: not yet, not today, or nothing to
    announce). Commits."""
    from app import features
    from app.services import coaching as co
    from app.services import coaching_today as ct

    now = now or datetime.now(UTC)
    if not features.coaching_for(user):
        return 0
    c = await co.clock(db, user, now)
    local = _local(c.now, c.zone)
    if plan.morning_push_on == c.today or not AT <= local < LATEST:
        return 0
    tokens = (await db.scalars(select(PushToken).where(PushToken.user_id == user.id,
                                                      PushToken.morning.is_(True)))).all()
    if not tokens:
        return 0
    await co.sync(db, plan, user, c.now)  # the morning's reading: matched runs, the form, the calendar
    if co.form_on(plan, user) and local < WAIT_UNTIL and not _night_seen(plan, c.today):
        await db.commit()  # the night has not reached Santé yet: asked again at the next round
        return 0
    plan.morning_push_on = c.today  # decided for today, sent or not: never twice
    row = await _today(db, plan.id, c.today)
    await db.commit()
    if row is None:
        return 0
    body = ct.announce(row)
    from app.services import push_ressenti
    url = push_ressenti.link(f"/coaching?d={c.today.isoformat()}")
    messages = [{"to": t.token, "title": TITLE, "body": body, "data": {"url": url}, "sound": "default"}
                for t in tokens]

    dead = await push_ressenti.send(messages)
    if dead:
        await db.execute(delete(PushToken).where(PushToken.token.in_(dead)))
        await db.commit()
    return len(messages) - len(dead)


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
