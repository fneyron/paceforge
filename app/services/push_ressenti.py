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
RECEIPTS_URL = "https://exp.host/--/api/v2/push/getReceipts"
RECEIPTS_AFTER_S = 20 * 60
TOKEN = re.compile(r"^Expo(nent)?PushToken\[[A-Za-z0-9_-]{10,120}\]$")
PLATFORMS = ("ios", "android")
MAX_PHONES = 5  # per account: the oldest is dropped past it
WITHIN = timedelta(hours=6)  # a run that ended longer ago is not asked about by push (the calendar still asks)
TITLE = "C’était comment ?"


def link(path: str) -> str:
    """The page a tap opens, as a full address: the app opens only PaceForge's own (mobile/src/reminders.openedUrl),
    and a bare path opened nothing (owner, 21 Dec 2026: « quand j'ai cliqué sur les notifs il ne s'est rien passé »)."""
    from urllib.parse import quote

    from app.config import settings

    # the apps installed before 24 Dec 2026 open nothing but /coaching: any other page goes through it (routers/coaching
    # › `ouvrir`). « C'était comment ? » opened /activity/… directly since 23 Dec, and a tap did nothing
    if path.split("#")[0].split("?")[0] != "/coaching":
        path = f"/coaching?ouvrir={quote(path, safe='')}"
    return settings.BASE_URL.rstrip("/") + path


OPENED = re.compile(r"^/(activity/\d+|coaching/evenements(/\d+)?|coaching/athletes/\d+|settings|mise-a-jour|simulator/routes/\d+)(\?outil=[a-z-]+)?(#[a-z0-9-]+)?$")


def opened(path: str | None) -> str | None:
    """The page asked by `ouvrir`, one a notification may open; None for anything else."""
    return path if path and OPENED.match(path) else None


def valid(token: str) -> bool:
    return bool(TOKEN.match(token or ""))


async def register(db: AsyncSession, user_id: int, token: str, platform: str, now: datetime | None = None,
                   morning: bool = False, ring: bool = False) -> None:
    """The phone's token for this account (taken back from another account signed in before on the same phone).
    `morning`: its app takes « Séance du jour » by push (services/push_matin) instead of scheduling it itself.
    `ring`: its app holds the coach's ringtone (services/coach_call)."""
    now = now or datetime.now(UTC)
    row = await db.scalar(select(PushToken).where(PushToken.token == token))
    if row is None:
        row = PushToken(user_id=user_id, token=token, platform=platform)
        db.add(row)
    row.user_id, row.platform, row.last_seen_at, row.morning, row.ring = user_id, platform, now, morning, ring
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
    accepted: dict[str, str] = {}  # Expo's ticket: the phone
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
                elif ticket.get("id"):
                    accepted[str(ticket["id"])] = msg["to"]
    if accepted:
        enqueue_receipts(accepted)
    return dead


def enqueue_receipts(tickets: dict[str, str]) -> None:
    """Expo takes a message before Apple or Google does: what they answered is read later (docs.expo.dev: 15 min)."""
    from app.celery_app import celery_app

    try:
        celery_app.send_task("paceforge.push_receipts", args=[tickets], countdown=RECEIPTS_AFTER_S, retry=False)
    except Exception:
        logger.warning("Push: the receipts of %d messages will not be read", len(tickets), exc_info=True)


async def read_receipts(db: AsyncSession, tickets: dict[str, str]) -> int:
    """What Apple and Google answered: a phone where the app is gone is forgotten (how many), any other refusal is
    logged as an error (mailed: a key missing or expired silences every phone)."""
    dead, reasons = [], set()
    ids = list(tickets)
    async with httpx.AsyncClient(timeout=15) as client:
        for i in range(0, len(ids), 300):
            r = await client.post(RECEIPTS_URL, json={"ids": ids[i:i + 300]}, headers={"Accept": "application/json"})
            r.raise_for_status()
            for ticket, receipt in ((r.json() or {}).get("data") or {}).items():
                if receipt.get("status") != "error":
                    continue
                reason = (receipt.get("details") or {}).get("error")
                if reason == "DeviceNotRegistered" and ticket in tickets:
                    dead.append(tickets[ticket])
                else:
                    reasons.add(str(reason or "unknown"))
    if dead:
        await db.execute(delete(PushToken).where(PushToken.token.in_(dead)))
        await db.commit()
    if reasons:
        logger.error("Push refused by Apple or Google: %s", ", ".join(sorted(reasons)))
    return len(dead)


async def deliver(db: AsyncSession, tokens: list[str], title: str, body: str, path: str,
                  ttl: int | None = None) -> int:
    """One notification to each of these phones, the dead ones forgotten; how many it was sent to. `ttl`: the seconds
    after which a phone still off no longer gets it. Commits when a phone is forgotten."""
    from app.services import coach_call

    # the coach's call rings: its own sound (iPhone) and channel (Android), on the phones whose app holds them
    rings = set()
    if path == coach_call.PATH and tokens:
        rings = set((await db.scalars(select(PushToken.token).where(PushToken.token.in_(tokens),
                                                                    PushToken.ring.is_(True)))).all())
    messages: list[dict] = [{"to": t, "title": title, "body": body, "data": {"url": link(path)}, "priority": "high",
                             **({"sound": coach_call.SOUND, "channelId": coach_call.CHANNEL} if t in rings
                                else {"sound": "default"}),
                             **({"ttl": ttl} if ttl else {})} for t in tokens]
    dead = await send(messages)
    if dead:
        await db.execute(delete(PushToken).where(PushToken.token.in_(dead)))
        await db.commit()
    return len(messages) - len(dead)


async def ask_after_run(db: AsyncSession, user_id: int, now: datetime | None = None) -> int:
    """The task's body: the plan read again, then « C'était comment ? » for the session the run was linked to. How many
    phones it was sent to. Committed here."""
    from app import features
    from app.services import coaching as co
    from app.services import notifications

    now = now or datetime.now(UTC)
    user = await db.get(User, user_id)
    if user is None or not features.coaching_for(user) or not notifications.wants(user, notifications.FEEL):
        return 0
    tokens = (await db.scalars(select(PushToken).where(PushToken.user_id == user_id))).all()
    if not tokens:
        logger.info("Push: no phone to ask user %d after a run", user_id)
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
    # the session's one page, at its ressenti
    return await deliver(db, [t.token for t in tokens], TITLE, f"{name} : dis comment tu l’as sentie, en un toucher.",
                         f"/activity/{row.activity_id}#ressenti")
