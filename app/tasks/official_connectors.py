"""The official connectors' work in the Celery worker (app.connectors): the web request that receives a push only
checks it and queues it here. Every task does nothing once its connector is switched off (a message queued before)."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select

from app.celery_app import celery_app
from app.config import settings
from app.connectors import ERASED_WITH_LINK, ready

logger = logging.getLogger(__name__)

NIGHT_RETRY_S = 30 * 60  # a night value waiting for its night is tried again every 30 min…
NIGHT_TRIES = 8  # … for 4 hours (Garmin sends the sleep summary when the watch syncs after waking)
REFRESH_WITHIN = timedelta(days=7)  # the hourly round refreshes a pair whose refresh token lapses sooner (base.refresh_due)


@celery_app.task(name="paceforge.official_garmin_push", ignore_result=True)
def garmin_push(summary_type: str, entries: list[dict]) -> None:
    """One Garmin push (its items already matched to their links, health ones only for consenting athletes)."""
    if not ready("garmin"):
        return
    waiting = asyncio.run(_garmin_push(summary_type, entries))
    for w in waiting:
        garmin_night.apply_async(args=[w["conn"], w["day"], w["metric"], w["readings"], w["fallback"], 1],
                                 countdown=NIGHT_RETRY_S)


async def _garmin_push(summary_type: str, entries: list[dict]) -> list[dict]:
    from app.connectors import garmin_connect
    from app.database import get_task_session

    async with get_task_session() as db:
        return await garmin_connect.process(db, summary_type, entries)


@celery_app.task(name="paceforge.official_garmin_night", ignore_result=True)
def garmin_night(conn_id: int, day: str, metric: str, readings: list, fallback: list | None, attempt: int) -> None:
    """A night's HRV or heart rate waiting for that night's sleep summary: tried again, then (at the last try) the HRV
    on its own window, the heart rate dropped."""
    if not ready("garmin"):
        return
    final = attempt >= NIGHT_TRIES
    outcome = asyncio.run(_garmin_night(conn_id, day, metric, readings, fallback, final))
    if outcome == "waiting":
        garmin_night.apply_async(args=[conn_id, day, metric, readings, fallback, attempt + 1], countdown=NIGHT_RETRY_S)


async def _garmin_night(conn_id: int, day: str, metric: str, readings, fallback, final: bool) -> str:
    from app.connectors import garmin_connect
    from app.database import get_task_session

    async with get_task_session() as db:
        return await garmin_connect.deferred_night(db, conn_id, day, metric, readings, fallback, final)


@celery_app.task(name="paceforge.official_coros_push", ignore_result=True)
def coros_push(entries: list[dict]) -> None:
    """One COROS push: workout summaries, each for its link ({"conn": id, "item": …})."""
    if not ready("coros"):
        return
    asyncio.run(_coros_push(entries))


async def _coros_push(entries: list[dict]) -> None:
    from app.connectors import base, coros_partner
    from app.database import get_task_session
    from app.models.official_connection import OfficialConnection

    by_conn: dict[int, list[dict]] = {}
    for e in entries:
        if isinstance(e.get("conn"), int) and isinstance(e.get("item"), dict):
            by_conn.setdefault(e["conn"], []).append(e["item"])
    async with get_task_session() as db:
        for conn_id, items in by_conn.items():
            conn = await db.get(OfficialConnection, conn_id)
            if conn is None or conn.provider != "coros" or conn.status != base.ACTIVE:
                continue
            mine = [i for i in items if coros_partner.open_id(i) == conn.provider_user_id]  # never trust a mismatch
            try:
                await coros_partner.process_push(db, conn, mine)
                await db.commit()
            except Exception:
                logger.exception("COROS official push failed for user %d", conn.user_id)
                await db.rollback()


@celery_app.task(name="paceforge.official_coros_sync", ignore_result=True)
def coros_sync(conn_id: int, backfill: bool = False) -> dict | None:
    """One COROS link's pull: its three months right after connecting (backfill), else its last week."""
    if not ready("coros"):
        return None
    return asyncio.run(_coros_sync(conn_id, backfill))


async def _coros_sync(conn_id: int, backfill: bool) -> dict | None:
    from app.connectors import coros_partner
    from app.database import get_task_session
    from app.models.official_connection import OfficialConnection

    async with get_task_session() as db:
        conn = await db.get(OfficialConnection, conn_id)
        if conn is None or conn.provider != "coros":
            return None
        outcome = await coros_partner.run_sync(db, conn, backfill=backfill)
        return None if outcome is None else {"ok": bool(outcome.get("ok"))}


@celery_app.task(name="paceforge.official_wahoo_push", ignore_result=True)
def wahoo_push(entries: list[dict]) -> None:
    """One Wahoo webhook event: a workout summary for its link ({"conn": id, "user": Wahoo id, "item": …})."""
    if not ready("wahoo"):
        return
    asyncio.run(_push("wahoo", entries))


@celery_app.task(name="paceforge.official_oura_push", ignore_result=True)
def oura_push(entries: list[dict]) -> None:
    """One Oura webhook event: a sleep's id for its link ({"conn": id, "user": Oura id, "item": {event_type,
    object_id}})."""
    if not ready("oura"):
        return
    asyncio.run(_push("oura", entries))


@celery_app.task(name="paceforge.official_whoop_push", ignore_result=True)
def whoop_push(entries: list[dict]) -> None:
    """One WHOOP webhook event: a sleep's id for its link ({"conn": id, "user": WHOOP id, "item": {type, id}})."""
    if not ready("whoop"):
        return
    asyncio.run(_push("whoop", entries))


@celery_app.task(name="paceforge.official_withings_push", ignore_result=True)
def withings_push(entries: list[dict]) -> None:
    """One Withings notification: the days it names for its link ({"conn": id, "user": Withings id, "item": {appli,
    startdate, enddate}})."""
    if not ready("withings"):
        return
    asyncio.run(_push("withings", entries))


@celery_app.task(name="paceforge.official_polar_push", ignore_result=True)
def polar_push(entries: list[dict]) -> None:
    """One Polar webhook event for its link ({"conn": id, "user": Polar id, "item": …}): an exercise's {entity_id},
    or the {event, date} of a night or of a day's heart rate."""
    if not ready("polar"):
        return
    asyncio.run(_push("polar", entries))


async def _push(provider: str, entries: list[dict]) -> None:
    """Wahoo's and Polar's pushes: each entry for its link, only when the link is still active and still the
    provider account the push named (never trust a mismatch)."""
    from app.connectors import base
    from app.database import get_task_session
    from app.models.official_connection import OfficialConnection

    spec = base.module(provider)
    by_conn: dict[int, list[dict]] = {}
    for e in entries:
        if isinstance(e.get("conn"), int) and isinstance(e.get("item"), dict):
            by_conn.setdefault(e["conn"], []).append(e)
    async with get_task_session() as db:
        for conn_id, mine in by_conn.items():
            conn = await db.get(OfficialConnection, conn_id)
            if conn is None or conn.provider != provider or conn.status != base.ACTIVE:
                continue
            items = [e["item"] for e in mine if str(e.get("user")) == conn.provider_user_id]
            if not items:
                continue
            try:
                await spec.process_push(db, conn, items)
                await db.commit()
            except Exception:
                logger.exception("%s official push failed for user %d", spec.NAME, conn.user_id)
                await db.rollback()


@celery_app.task(name="paceforge.official_wahoo_sync", ignore_result=True)
def wahoo_sync(conn_id: int, backfill: bool = False) -> dict | None:
    """One Wahoo link's pull: a few pages of workouts right after connecting (backfill), else the latest page."""
    if not ready("wahoo"):
        return None
    return asyncio.run(_sync("wahoo", conn_id, backfill))


@celery_app.task(name="paceforge.official_polar_sync", ignore_result=True)
def polar_sync(conn_id: int, backfill: bool = False) -> dict | None:
    """One Polar link's pull: the exercises Polar lists (its last 30 days), the nights and the day's heart rate."""
    if not ready("polar"):
        return None
    return asyncio.run(_sync("polar", conn_id, backfill))


async def _sync(provider: str, conn_id: int, backfill: bool) -> dict | None:
    from app.connectors import base
    from app.database import get_task_session
    from app.models.official_connection import OfficialConnection

    async with get_task_session() as db:
        conn = await db.get(OfficialConnection, conn_id)
        if conn is None or conn.provider != provider:
            return None
        outcome = await base.module(provider).run_sync(db, conn, backfill=backfill)
        return None if outcome is None else {"ok": bool(outcome.get("ok"))}


@celery_app.task(name="paceforge.official_oura_sync", ignore_result=True)
def oura_sync(conn_id: int, backfill: bool = False) -> dict | None:
    """One Oura link's pull: its 30 last nights right after connecting (backfill), else its last 3."""
    if not ready("oura"):
        return None
    return asyncio.run(_sync("oura", conn_id, backfill))


@celery_app.task(name="paceforge.official_whoop_sync", ignore_result=True)
def whoop_sync(conn_id: int, backfill: bool = False) -> dict | None:
    """One WHOOP link's pull: its 30 last nights right after connecting (backfill), else its last 3."""
    if not ready("whoop"):
        return None
    return asyncio.run(_sync("whoop", conn_id, backfill))


@celery_app.task(name="paceforge.official_withings_sync", ignore_result=True)
def withings_sync(conn_id: int, backfill: bool = False) -> dict | None:
    """One Withings link's pull: its 30 last nights and 90 days of weigh-ins right after connecting (backfill, its
    notifications subscribed then), else its last 3 days."""
    if not ready("withings"):
        return None
    return asyncio.run(_sync("withings", conn_id, backfill))


# ── the plan's sessions on the athlete's watch (services/watch_targets) ─────

@celery_app.task(name="paceforge.watch_workouts", ignore_result=True)
def watch_workouts(user_id: int, attempt: int = 1) -> dict | None:
    """One athlete's watch brought in step with the plan (queued a minute after a change, by the rounds); a run
    Garmin stopped (429, 5xx, timeout) or another worker held is tried again later, RETRIES times, then the hourly
    round. Nothing while the target is off."""
    from app.services import watch_targets

    if not watch_targets.any_enabled():
        return None
    try:
        outcome = asyncio.run(_watch(user_id))
    except Exception:
        logger.exception("Watch targets: the sending failed for user %d", user_id)
        return None
    if any(v in ("later", "busy") for v in outcome.values()) and attempt <= watch_targets.RETRIES:
        watch_targets.queue(user_id, countdown=watch_targets.RETRY_S * attempt, attempt=attempt + 1)
    return outcome


async def _watch(user_id: int) -> dict:
    from app.database import get_task_session
    from app.services import watch_targets

    async with get_task_session() as db:
        return await watch_targets.run(db, user_id)


async def watch_round(db, now=None) -> int:
    """The hourly look at every athlete whose switch is on: the task queued for those whose plan changed since what
    was sent (a follower's change, a session moved by the agenda's round). How many were queued."""
    from app.connectors import base
    from app.models.official_connection import OfficialConnection
    from app.services import watch_targets

    providers = [p for p in watch_targets.TARGETS if watch_targets.enabled(p)]
    if not providers:
        return 0
    if await watch_targets.follow_all(db):  # no switch: a link that grants the sending sends
        await db.commit()
    ids = (await db.execute(select(OfficialConnection.user_id).where(
        OfficialConnection.provider.in_(providers), OfficialConnection.status == base.ACTIVE,
        OfficialConnection.workouts_on_at.is_not(None)).distinct())).scalars().all()
    queued = 0
    for user_id in sorted(ids):
        try:
            queued += await watch_targets.check(db, user_id, now)
        except Exception:
            logger.exception("Watch targets: the hourly look failed for user %d", user_id)
            await db.rollback()
    return queued


# the pull right after connecting, per provider (routers.official_connectors)
SYNC_TASKS = {"coros": coros_sync, "wahoo": wahoo_sync, "polar": polar_sync, "oura": oura_sync, "whoop": whoop_sync,
              "withings": withings_sync}
# the providers the hourly round pulls when due (each its SYNC_EVERY)
PULLED = ("coros", "wahoo", "polar", "oura", "whoop", "withings")
# the providers whose tokens the round refreshes ahead: COROS and Garmin (a Garmin push-only link must keep a working
# refresh token); Wahoo's last two hours, Oura's, WHOOP's and Withings' are refreshed when used (pulled twice a day),
# Polar's last years without any refresh token
REFRESHED = ("coros", "garmin")


@celery_app.task(name="paceforge.official_round")
def official_round() -> dict:
    """Hourly (beat, only while a connector is active): the COROS links not pulled for 2 hours and the Wahoo, Polar,
    Oura, WHOOP and Withings ones not pulled for 12 hours (their webhooks bring what is new; the pull catches a missed push), and
    every COROS and Garmin link whose tokens lapse within a week refreshed (Garmin's push-only links included:
    deregistering one later needs a working refresh token); Oura's and WHOOP's data left without a link erased, Oura's
    webhook subscriptions renewed before they lapse."""
    try:
        return asyncio.run(_round())
    except Exception:
        logger.exception("Official connectors round failed")
        return {"error": "failed"}


async def _round() -> dict:
    from app.connectors import base
    from app.database import get_task_session
    from app.models.official_connection import OfficialConnection

    pulled = refreshed = failed = 0
    async with get_task_session() as db:
        providers = [p for p in REFRESHED if ready(p)]
        ids = (await db.execute(select(OfficialConnection.id).where(
            OfficialConnection.provider.in_(providers), OfficialConnection.status == base.ACTIVE)
            .order_by(OfficialConnection.id))).scalars().all() if providers else []
        for conn_id in ids:
            conn = await db.get(OfficialConnection, conn_id)
            if conn is None:
                continue
            try:
                if await base.refresh_due(db, conn, REFRESH_WITHIN):
                    refreshed += 1
            except Exception:
                logger.warning("Official tokens of connection %d not refreshed", conn_id, exc_info=True)
                await db.rollback()
                failed += 1
        for provider in (p for p in PULLED if ready(p)):
            spec = base.module(provider)
            due_before = datetime.now(timezone.utc) - spec.SYNC_EVERY + timedelta(minutes=10)
            due_ids = (await db.execute(select(OfficialConnection.id).where(
                OfficialConnection.provider == provider, OfficialConnection.status == base.ACTIVE,
                or_(OfficialConnection.last_sync_at.is_(None), OfficialConnection.last_sync_at < due_before))
                .order_by(OfficialConnection.last_sync_at.asc().nulls_first()))).scalars().all()
            for conn_id in due_ids:
                conn = await db.get(OfficialConnection, conn_id)
                if conn is None:
                    continue
                try:
                    outcome = await spec.run_sync(db, conn)
                except Exception:
                    logger.exception("%s official pull crashed for connection %d", spec.NAME, conn_id)
                    await db.rollback()
                    outcome = {"ok": False}
                if outcome and outcome.get("ok"):
                    pulled += 1
                elif outcome:
                    failed += 1
                await asyncio.sleep(1)
        erasing = [p for p in ERASED_WITH_LINK if ready(p)]
        if erasing:  # Oura's and WHOOP's rows with no link left, or a link left « à reconnecter » (wearable_data)
            from app.services import wearable_data

            try:
                await wearable_data.sweep(db, erasing)
            except Exception:
                logger.exception("Official connectors: the Oura/WHOOP sweep failed")
                await db.rollback()
        if ready("oura") and settings.OURA_WEBHOOK_VERIFICATION_TOKEN.strip():  # Oura's subscriptions lapse
            from app.connectors import oura

            try:
                await oura.renew_webhooks()
            except Exception:
                logger.warning("Oura webhook subscriptions not renewed", exc_info=True)
        try:  # the plan's sessions on the watches (services/watch_targets): queued where they changed
            await watch_round(db)
        except Exception:
            logger.exception("Watch targets: the hourly look failed")
            await db.rollback()
    logger.info("Official connectors round: %d pulled, %d refreshed, %d failed", pulled, refreshed, failed)
    return {"pulled": pulled, "refreshed": refreshed, "failed": failed}
