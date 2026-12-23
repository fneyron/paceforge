"""« C'était comment ? » sent to the phone as soon as a run is detected (owner, 2026-12-20: « Met les notification des
appli quand une séance est détecté non ? Pour le ressenti ? »).

A new activity committed (services/new_activity, whatever its source: Strava, COROS, the official connectors) queues
`paceforge.push_ressenti` for its athlete, two minutes later (a second source's copy is merged by then). The task
reads the plan as its page would (coaching.sync: the run is linked to its session), then, for the session done today
or yesterday by that run whose ressenti is not said yet and never asked by push, sends one notification to each phone
the athlete signed in on with the app (push_tokens), through Expo's push service. One per session, never twice
(coaching_sessions.ressenti_asked_at). Nothing about health in it: the session's name as the plan holds it.

The phone registers its token from the app's page (POST /coaching/push); a sign-out on that phone forgets it
(routers/auth, cookie `pf_push`); a token Expo calls DeviceNotRegistered is deleted.
"""
from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import Activity
from app.models.push import PushToken
from app.models.user import User

logger = logging.getLogger(__name__)

EXPO_URL = "https://exp.host/--/api/v2/push/send"  # docs.expo.dev/push-notifications/sending-notifications
TOKEN = re.compile(r"^Expo(nent)?PushToken\[[A-Za-z0-9_-]{10,120}\]$")
PLATFORMS = ("ios", "android")
MAX_PHONES = 5  # per account: the oldest is dropped past it
WITHIN = timedelta(hours=6)  # a run that ended longer ago is not asked about by push (the calendar still asks)
TITLE = "C’était comment ?"


def link(path: str) -> str:
    """The page a tap opens, as a full address: the app opens only PaceForge's own (mobile/src/reminders.openedUrl),
    and a bare path opened nothing (owner, 21 Dec 2026: « quand j'ai cliqué sur les notifs il ne s'est rien passé »)."""
    from app.config import settings

    return settings.BASE_URL.rstrip("/") + path


def valid(token: str) -> bool:
    return bool(TOKEN.match(token or ""))


async def register(db: AsyncSession, user_id: int, token: str, platform: str, now: datetime | None = None,
                   morning: bool = False) -> None:
    """The phone's token for this account (taken back from another account signed in before on the same phone).
    `morning`: its app takes « Séance du jour » by push (services/push_matin) instead of scheduling it itself."""
    now = now or datetime.now(UTC)
    row = await db.scalar(select(PushToken).where(PushToken.token == token))
    if row is None:
        row = PushToken(user_id=user_id, token=token, platform=platform)
        db.add(row)
    row.user_id, row.platform, row.last_seen_at, row.morning = user_id, platform, now, morning
    await db.flush()
    rows = (await db.scalars(select(PushToken).where(PushToken.user_id == user_id)
                             .order_by(PushToken.last_seen_at.desc(), PushToken.id.desc()))).all()
    for old in rows[MAX_PHONES:]:
        await db.delete(old)


async def forget(db: AsyncSession, token: str) -> None:
    """The token of the phone signing out (its pf_push cookie, URL-encoded by the page)."""
    from urllib.parse import unquote

    token = unquote(token or "")
    if valid(token):
        await db.execute(delete(PushToken).where(PushToken.token == token))


# ── after a new activity ─────────────────────────────────────────────────────

def wants_activity(act: Activity, now: datetime) -> bool:
    from app import features
    from app.services import new_activity

    return features.coaching_enabled() and new_activity.recent(act, now, WITHIN)


def enqueue(user_id: int) -> None:
    from app.celery_app import celery_app
    from app.services import new_activity

    celery_app.send_task("paceforge.push_ressenti", args=[user_id], countdown=new_activity.DELAY_S, retry=False)


def _subscribe() -> None:
    from app.services import new_activity

    # looked up at each call (the tests replace them)
    new_activity.subscribe("push", lambda act, now: wants_activity(act, now), lambda user_id: enqueue(user_id))


_subscribe()


async def send(messages: list[dict]) -> list[str]:
    """Expo's push service, 100 messages a request; the tokens it calls DeviceNotRegistered."""
    dead: list[str] = []
    async with httpx.AsyncClient(timeout=15) as client:
        for i in range(0, len(messages), 100):
            batch = messages[i:i + 100]
            r = await client.post(EXPO_URL, json=batch, headers={"Accept": "application/json"})
            r.raise_for_status()
            for msg, ticket in zip(batch, (r.json() or {}).get("data") or []):
                if ticket.get("status") == "error":
                    reason = (ticket.get("details") or {}).get("error")
                    if reason == "DeviceNotRegistered":
                        dead.append(msg["to"])
                    else:
                        logger.warning("Push refused by Expo: %s", reason or ticket.get("message"))
    return dead


async def ask_after_run(db: AsyncSession, user_id: int, now: datetime | None = None) -> int:
    """The task's body: the plan read again, then « C'était comment ? » for the session the run was linked to. How many
    phones it was sent to. Committed here."""
    from app import features
    from app.services import coaching as co

    now = now or datetime.now(UTC)
    user = await db.get(User, user_id)
    if user is None or not features.coaching_for(user):
        return 0
    tokens = (await db.scalars(select(PushToken).where(PushToken.user_id == user_id))).all()
    if not tokens:
        return 0
    plan = await co.get_plan(db, user_id)
    if plan is None:
        return 0
    await co.sync(db, plan, user, now)
    today = (await co.clock(db, user, now)).today
    waiting = [r for r in co.awaiting_debrief(await co.sessions_of(db, plan), today)
               if r.activity_id is not None and r.ressenti_asked_at is None and r.day >= today - timedelta(days=1)]
    # only a session whose run just arrived (owner, 21 Dec 2026: two « C'était comment ? » after one evening run, the
    # second about the day before's run): an older session still waiting is the calendar's to ask, never a push's
    from app.services import new_activity

    runs = {a.id: a for a in (await db.scalars(select(Activity).where(
        Activity.id.in_([r.activity_id for r in waiting])))).all()} if waiting else {}
    waiting = [r for r in waiting if r.activity_id in runs and new_activity.recent(runs[r.activity_id], now, WITHIN)]
    if not waiting:
        await db.commit()
        return 0
    row = waiting[0]
    row.ressenti_asked_at = now
    await db.commit()  # asked once, even if the sending fails: never twice
    from app.services import coaching_view as cv
    from app.services.viz import hm

    name = f"{cv.session_name(row)} {hm(row.done_minutes or row.minutes)}"
    url = link(f"/activity/{row.activity_id}#ressenti")  # the session's one page, at its ressenti
    messages = [{"to": t.token, "title": TITLE, "body": f"{name} : dis comment tu l’as sentie, en un toucher.",
                 "data": {"url": url}, "sound": "default"} for t in tokens]
    dead = await send(messages)
    if dead:
        await db.execute(delete(PushToken).where(PushToken.token.in_(dead)))
        await db.commit()
    return len(messages) - len(dead)
