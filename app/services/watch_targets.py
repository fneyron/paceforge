"""Coaching › « Envoyer mes séances sur ma montre » (owner, 8 Dec 2026: « Il faut que le plan soit envoyé à sa montre
maintenant »): the plan's coming sessions as structured workouts on the athlete's watch platform, scheduled on their
day, kept in step with the plan (docs/official-connectors.md › « Contrat Garmin », docs/coaching.md).

The watch targets: Garmin's Training API first (app/connectors/garmin_training); another platform is one more entry
in TARGETS, a module with the same names (PROVIDER, granted, workout, digest, Api and its errors), and, when it takes
less than Garmin, `sends` (which sessions) and WINDOW_DAYS: Wahoo (app/connectors/wahoo_plans), 7 days, never a race;
MyWhoosh through Intervals.icu (app/connectors/mywhoosh),
the rides of the next 7 days.

Who: an athlete whose official link is active, grants the platform's permission (Garmin: WORKOUT_IMPORT) and who
turned the switch on in Réglages (official_connections.workouts_on_at; off by default, kept by a re-authorisation,
gone with the link). Nothing exists while GARMIN_TRAINING_ENABLED is off: no switch, no line, no task, no call.

What: the sessions still planned of the next WINDOW_DAYS days (today included), never a session done or missed, never
a rest day (none exists), never a day the athlete said they are not available. A session already sent is updated
when its payload changes (its hash: nothing is sent while it is the same), moved when its day changes, deleted when it
is cancelled, removed, made unavailable, missed, moved beyond the window, when the plan is redone or stopped, when the
switch is turned off. A session done, or a day behind, is left as it is on the watch and forgotten here.

When (`queue`, a Celery task a minute later, one link at a time: `claim`): after the plan's own reading when what it
would send changed (coaching.sync's end, the athlete's own readings and the rounds — a follower's page never queues
it, and never shows the watch's state), after an AI adjustment applied, after « Arrêter le coaching », the switch
turned on, Garmin's permission granted; the hourly round checks every athlete with the switch on (a follower's change
reaches the watch within the hour) and the daily round sends each one's window again through the hashes (a new day
enters it, a new maximum heart rate). Garmin's errors never fail the athlete's action: a 429, a 5xx, a timeout stop
the run, tried again later; a 412 reads the permissions again; a 401 refreshes the token once (base.access_token).
A session the platform refuses (`Rejected`, a 400 or a 422) never holds back the others: it is left, said once as an
error (error_alerts mails it), tried again by the hourly round.
"""
import asyncio
import hashlib
import json
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.connectors import base, garmin_training, mywhoosh, ready, wahoo_plans
from app.models.official_connection import OfficialConnection, WatchWorkout

logger = logging.getLogger(__name__)

TARGETS = {"garmin": garmin_training, "wahoo": wahoo_plans, "mywhoosh": mywhoosh}
WINDOW_DAYS = 14  # choix pratique: two weeks ahead, what a watch's calendar shows usefully; extended each day
DELAY_S = 60  # choix pratique: the task a minute after a change (several changes, one run)
RETRY_S = 10 * 60  # a run Garmin stopped (429, 5xx, timeout): tried again 10, 20, 30 min later…
RETRIES = 3  # … then the hourly round
CLAIM_TTL = timedelta(minutes=15)
_said: set[tuple] = set()  # the refusals already said by this process: one alert each, not one an hour
LET_GO_S = 5  # disconnecting: the sessions sent are deleted within 5 s at most, the rest stays at Garmin


def enabled(provider: str = "garmin") -> bool:
    if provider == "garmin":
        return bool(settings.GARMIN_TRAINING_ENABLED) and ready("garmin")
    if provider == "wahoo":
        return bool(settings.WAHOO_PLANS_ENABLED) and ready("wahoo")
    return provider in TARGETS and ready(provider)


def any_enabled() -> bool:
    return any(enabled(p) for p in TARGETS)


def source_hash(row) -> str:
    """What a page's reading compares: the session as the plan holds it (its day, kind, duration, structure)."""
    return hashlib.sha256(json.dumps([row.day.isoformat(), row.kind, int(row.minutes), row.structure or None,
                                      row.status], sort_keys=True, ensure_ascii=False, default=str).encode()
                          ).hexdigest()


def eligible(rows, plan, today: date, spec=None) -> list:
    """The sessions sent: still planned, from today to the window's last day, not on a day the athlete said they
    are not available; those the target (`spec`) takes, when it does not take them all."""
    from app.services import coaching as co

    off = co.off_days(plan) if plan is not None else frozenset()
    last = today + timedelta(days=getattr(spec, "WINDOW_DAYS", WINDOW_DAYS) - 1)
    sends = getattr(spec, "sends", None)
    return [r for r in rows if r.status == co.PLANNED and today <= r.day <= last and r.day not in off
            and r.id is not None and (sends is None or sends(r))]


async def links(db: AsyncSession, user_id: int) -> list[OfficialConnection]:
    """The athlete's links that send: active, the switch on, the permission granted, the target enabled."""
    providers = [p for p in TARGETS if enabled(p)]
    if not providers:
        return []
    rows = (await db.execute(select(OfficialConnection).where(
        OfficialConnection.user_id == user_id, OfficialConnection.provider.in_(providers),
        OfficialConnection.status == base.ACTIVE, OfficialConnection.workouts_on_at.is_not(None)))).scalars().all()
    return [c for c in rows if TARGETS[c.provider].granted(c.scopes)]


async def _records(db: AsyncSession, user_id: int, provider: str) -> list[WatchWorkout]:
    return list((await db.execute(select(WatchWorkout).where(
        WatchWorkout.user_id == user_id, WatchWorkout.provider == provider).order_by(WatchWorkout.id))).scalars())


async def stale(db: AsyncSession, user_id: int, rows, plan, today: date) -> bool:
    """Whether what the plan would send differs from what was sent (by the sessions' own hashes: cheap, no target
    read)."""
    conns = await links(db, user_id)
    if not conns:
        return False
    for conn in conns:
        want = {r.id: source_hash(r) for r in eligible(rows, plan, today, TARGETS[conn.provider])}
        # one without its day (the run stopped between the two calls) is not on the watch yet
        have = {w.session_id: w.source_hash if w.schedule_id is not None else None
                for w in await _records(db, user_id, conn.provider)}
        if have != want:
            return True
    return False


async def note(db: AsyncSession, state, user) -> bool:
    """coaching.sync's end, for the athlete's own readings and the rounds: the task queued when the plan's sessions
    differ from what was sent. Never fails the reading."""
    if not any_enabled():
        return False
    try:
        if await stale(db, user.id, state.rows, state.plan, state.clock.today):
            queue(user.id)
            return True
    except Exception:
        logger.exception("Watch targets: the plan could not be compared for user %d", user.id)
    return False


async def check(db: AsyncSession, user_id: int, now: datetime | None = None) -> bool:
    """The hourly round's look at one athlete (the plan as stored, not read again): queued when it changed."""
    from app.models.user import User
    from app.services import coaching as co

    if not any_enabled() or not await links(db, user_id):
        return False
    user = await db.get(User, user_id)
    plan = await co.get_plan(db, user_id) if user is not None else None
    if user is None:
        return False
    rows = await co.sessions_of(db, plan) if plan is not None else []
    c = await co.clock(db, user, now)
    if await stale(db, user_id, rows, plan, c.today):
        queue(user_id)
        return True
    return False


def queue(user_id: int, countdown: int = DELAY_S, attempt: int = 1) -> None:
    """The athlete's sending, in the worker, `countdown` seconds later (never in a page's request)."""
    if not any_enabled():
        return
    try:
        from app.tasks.official_connectors import watch_workouts

        watch_workouts.apply_async(args=[user_id, attempt], countdown=countdown, retry=False)
    except Exception:
        logger.exception("Watch targets: the sending could not be queued for user %d", user_id)


# ── the run (the worker: app.tasks.official_connectors.watch_workouts) ──────

async def claim(db: AsyncSession, conn: OfficialConnection) -> bool:
    now = datetime.now(timezone.utc)
    res = await db.execute(update(OfficialConnection).where(
        OfficialConnection.id == conn.id,
        or_(OfficialConnection.workouts_claimed_at.is_(None), OfficialConnection.workouts_claimed_at < now - CLAIM_TTL),
    ).values(workouts_claimed_at=now).execution_options(synchronize_session=False))
    await db.commit()
    return getattr(res, "rowcount", 0) == 1


async def release(db: AsyncSession, conn_id: int) -> None:
    await db.execute(update(OfficialConnection).where(OfficialConnection.id == conn_id).values(
        workouts_claimed_at=None).execution_options(synchronize_session=False))
    await db.commit()


async def targets_of(db: AsyncSession, user) -> tuple[float | None, object]:
    """The athlete's maximum heart rate and critical speed, as their page reads them."""
    from app.services import coaching as co
    from app.services import coaching_pace, heart_rate_reference

    c = await co.clock(db, user)
    try:
        reference = (await heart_rate_reference.for_athlete(db, user.id, c.today, zone=c.zone))["reference"]
    except Exception:
        logger.exception("Watch targets: the heart-rate reference failed for user %d", user.id)
        reference = user.max_heart_rate
    try:
        critical = await coaching_pace.for_athlete(db, user.id, c.today, streams=True)
    except Exception:
        logger.exception("Watch targets: the critical speed failed for user %d", user.id)
        critical = None
    return reference, critical


async def wanted(db: AsyncSession, user, spec, now: datetime | None = None) -> tuple[dict, dict, date]:
    """({session id: (row, payload, payload hash, source hash)} to be on the watch, {session id: row} of every
    session of the plan, today)."""
    from app import features
    from app.services import coaching as co
    from app.services import health_consent

    c = await co.clock(db, user, now)
    plan = await co.get_plan(db, user.id) if features.coaching_for(user) else None
    if plan is None:
        return {}, {}, c.today
    rows = await co.sessions_of(db, plan)
    chosen = eligible(rows, plan, c.today, spec)
    out: dict = {}
    if chosen:
        goal = await co.goal_light(db, plan)
        reference, critical = await targets_of(db, user)
        if spec is wahoo_plans and not health_consent.given(user):
            reference = None  # the Wahoo link asks no consent to health data: no heart-rate target without it
        for row in chosen:
            payload = spec.workout(row, reference=reference, critical=critical, goal=goal,
                                   pace_on=bool(settings.GARMIN_TRAINING_PACE))
            out[row.id] = (row, payload, spec.digest(payload), source_hash(row))
    return out, {r.id: r for r in rows}, c.today


async def run(db: AsyncSession, user_id: int, now: datetime | None = None) -> dict[str, str]:
    """Every enabled target of the athlete brought in step; {provider: outcome}."""
    out = {}
    for provider in TARGETS:
        if enabled(provider):
            try:
                out[provider] = await run_target(db, user_id, provider, now)
            except Exception:  # never the other watches held back
                await db.rollback()
                logger.exception("Watch targets: the sending to %s failed for user %d", provider, user_id)
                out[provider] = "failed"
    return out


async def run_target(db: AsyncSession, user_id: int, provider: str, now: datetime | None = None) -> str:
    """One target: « done », « idle » (nothing to send or delete), « later » (Garmin stopped it: tried again),
    « partial » (a session refused, the others sent),
    « busy » (another worker holds the link), « refused » (no permission), « reauth », « gone » (no link)."""
    from app.models.user import User

    spec = TARGETS[provider]
    conn = await base.connection_for(db, user_id, provider)
    if conn is None:
        await db.execute(delete(WatchWorkout).where(WatchWorkout.user_id == user_id, WatchWorkout.provider == provider))
        await db.commit()
        return "gone"
    if conn.status != base.ACTIVE or not base.tokens_readable(conn):
        return "reauth"
    user = await db.get(User, user_id)
    if user is None:
        return "gone"
    records = await _records(db, user_id, provider)
    follow(conn)  # no switch: sending as soon as the permission is granted
    on = conn.workouts_on_at is not None
    if not spec.granted(conn.scopes):
        if not on:  # off, and nothing can be deleted without the permission: forgotten
            await db.execute(delete(WatchWorkout).where(WatchWorkout.user_id == user_id,
                                                        WatchWorkout.provider == provider))
            await db.commit()
        return "refused"
    if not on and not records:
        return "idle"
    conn_id = conn.id
    if not await claim(db, conn):
        return "busy"
    try:
        want, rows, today = (await wanted(db, user, spec, now)) if on else ({}, {}, (now or datetime.now(
            timezone.utc)).date())
        return await _apply(db, conn, spec, records, want, rows, today)
    except BaseException:
        await db.rollback()
        raise
    finally:
        try:
            await release(db, conn_id)
        except Exception:
            logger.exception("Watch targets: the claim of connection %d not released", conn_id)


async def _apply(db, conn, spec, records: list[WatchWorkout], want: dict, rows: dict, today: date) -> str:
    from app.services import coaching as co

    calls, refused = 0, False
    gone = [w for w in records if w.session_id not in want]
    have = {w.session_id: w for w in records if w.session_id in want}
    async with base.http_client() as client:
        api = spec.Api(db, conn, client)
        try:
            for w in gone:
                row = rows.get(w.session_id) if w.session_id is not None else None
                if w.day < today or (row is not None and row.status == co.DONE):
                    await db.delete(w)  # the past, or done: left as it is on the watch
                    await db.commit()
                    continue
                try:
                    await _delete(api, w)
                except spec.Rejected as e:
                    refused = _refusal(conn, w.session_id, w.payload_hash, e)
                    continue
                await db.delete(w)
                await db.commit()
            for sid, (row, payload, digest, source) in sorted(want.items(), key=lambda x: (x[1][0].day, x[0])):
                api.payload = payload  # what a schedule may repeat of its session (Wahoo's)
                try:
                    await _put(db, conn, api, have.get(sid), sid, row, payload, digest, source)
                except spec.Rejected as e:
                    await db.commit()
                    refused = _refusal(conn, sid, digest, e)
            calls = api.calls
        except spec.Stop as e:
            await db.commit()
            logger.info("Watch targets: %s stopped for user %d (%s): tried again later", conn.provider, conn.user_id, e)
            return "later"
        except spec.Refused:
            scopes = await api.permissions()
            if scopes is not None:
                conn.scopes = scopes
                follow(conn)
            await db.commit()
            logger.info("Watch targets: %s refused the sending of user %d (permission)", conn.provider, conn.user_id)
            return "refused"
        except base.ConnectorError as e:  # the link to reconnect (refresh refused), a token no key reads
            await db.rollback()
            logger.info("Watch targets: %s link of user %d not usable (%s)", conn.provider, conn.user_id, e)
            return "reauth"
    if refused:
        return "partial"
    if calls:
        logger.info("Watch targets: %s in step for user %d (%d calls)", conn.provider, conn.user_id, calls)
    return "done" if calls else "idle"


async def _put(db, conn, api, w: WatchWorkout | None, sid: int, row, payload: dict, digest: str, source: str) -> None:
    """One session on its day at the provider: made, written again, moved, or nothing when it is already so."""
    spec = TARGETS[conn.provider]
    now = datetime.now(timezone.utc)
    says = getattr(spec, "SCHEDULE_SAYS", False)
    rewritten = False
    if w is None:
        w = WatchWorkout(user_id=conn.user_id, provider=conn.provider, session_id=sid, day=row.day,
                         workout_id=await api.create(payload), schedule_id=None, payload_hash=digest,
                         source_hash=source, updated_at=now)
        db.add(w)
        await db.commit()  # the workout exists at Garmin: never made twice
    elif w.payload_hash != digest:
        try:
            await api.update(w.workout_id, payload)
        except spec.Gone:  # deleted at Garmin meanwhile: made again, its old date let go
            if w.schedule_id is not None:
                try:
                    await api.unschedule(w.schedule_id)
                except spec.Gone:
                    pass
            w.workout_id, w.schedule_id = await api.create(payload), None
        rewritten = says and w.schedule_id is not None
        if not rewritten:  # else once its day repeats it too: a run stopped in between writes both again
            w.payload_hash = digest
    if w.schedule_id is None:
        w.schedule_id, w.day = await api.schedule(w.workout_id, row.day), row.day
    elif w.day != row.day or rewritten:
        try:
            await api.reschedule(w.schedule_id, w.workout_id, row.day)
        except spec.Gone:
            w.schedule_id = await api.schedule(w.workout_id, row.day)
        w.day = row.day
    w.payload_hash, w.source_hash = digest, source
    if db.is_modified(w):
        w.updated_at = now
    await db.commit()


def _refusal(conn, session_id: int | None, digest: str, e: Exception) -> bool:
    key = (conn.provider, session_id, digest)
    logger.log(logging.WARNING if key in _said else logging.ERROR,
               "Watch targets: %s refused session %s of user %d: %s", conn.provider, session_id, conn.user_id, e)
    _said.add(key)
    return True


async def _delete(api, w: WatchWorkout) -> None:
    """A session sent, deleted at the provider: its schedule, then the workout (each already gone is fine)."""
    spec = TARGETS[w.provider]
    if w.schedule_id is not None:
        try:
            await api.unschedule(w.schedule_id)
        except spec.Gone:
            pass
    try:
        await api.delete(w.workout_id)
    except spec.Gone:
        pass


def _today() -> date:
    """Today (UTC) as `let_go` reads it: its own name, so that a test sets the day instead of ageing with the calendar."""
    return datetime.now(timezone.utc).date()


async def let_go(db: AsyncSession, conn: OfficialConnection, tell_provider: bool) -> None:
    """The link removed (« Déconnecter », the account deleted, the health consent withdrawn, Garmin's
    deregistration): what was sent and is still to come deleted at the provider while the token works (best effort,
    LET_GO_S at most, never the athlete's action failed), then forgotten here."""
    if conn.provider not in TARGETS:
        return
    records = await _records(db, conn.user_id, conn.provider)
    if records and tell_provider and conn.status == base.ACTIVE and enabled(conn.provider) \
            and TARGETS[conn.provider].granted(conn.scopes):
        today = _today() - timedelta(days=1)  # a day's margin: any athlete's clock
        coming = [w for w in records if w.day >= today]

        async def clean() -> None:
            async with base.http_client(timeout=4) as client:
                api = TARGETS[conn.provider].Api(db, conn, client)
                for w in coming:
                    await _delete(api, w)

        try:
            await asyncio.wait_for(clean(), LET_GO_S)
        except Exception as e:  # a timeout included
            logger.info("Watch targets: the sessions sent of user %d not all deleted at %s: %r", conn.user_id,
                        conn.provider, e)
    await db.execute(delete(WatchWorkout).where(WatchWorkout.user_id == conn.user_id,
                                                WatchWorkout.provider == conn.provider))


async def coming(db: AsyncSession, user_id: int, provider: str) -> int:
    """How many sessions still to come the provider holds."""
    return sum(w.schedule_id is not None and w.day >= _today() for w in await _records(db, user_id, provider))


# ── what the pages show ─────────────────────────────────────────────────────

async def block(db: AsyncSession, user, provider: str = "garmin") -> dict | None:
    """Réglages' button in the link's block and Coaching › Options' line, shown only while the provider does not
    grant the sending (the one thing the athlete can do): None while the target is off, without an active link or
    without Coaching; else {"allowed": the permission granted, "on": sending}."""
    from app import features

    if not enabled(provider) or not features.coaching_for(user):
        return None
    conn = await base.connection_for(db, user.id, provider)
    if conn is None or conn.status != base.ACTIVE:
        return None
    return {"allowed": TARGETS[provider].granted(conn.scopes), "on": conn.workouts_on_at is not None,
            "provider": provider}


def follow(conn) -> bool:
    """No switch (owner, 9 Dec 2026: « Pas besoin d'interrupteur pour envoyer les séances, fais-le automatiquement »):
    the sessions go to the watch as soon as the provider grants the permission to send them — the athlete's choice
    is made on the provider's consent page — and stop when it is withdrawn. `workouts_on_at` remembers since when.
    True when the sending has just started (the caller queues the task)."""
    spec = TARGETS.get(conn.provider)
    if spec is None or not enabled(conn.provider):
        return False
    allowed = conn.status == base.ACTIVE and spec.granted(conn.scopes)
    if allowed and conn.workouts_on_at is None:
        conn.workouts_on_at = datetime.now(timezone.utc)
        return True
    if not allowed and conn.status == base.ACTIVE and conn.workouts_on_at is not None:
        conn.workouts_on_at = None  # the permission withdrawn: nothing more is tried
    return False


async def follow_all(db: AsyncSession) -> list[int]:
    """Every active link that grants the sending and does not send yet (made before the feature was on): started.
    The athletes to queue."""
    providers = [p for p in TARGETS if enabled(p)]
    if not providers:
        return []
    conns = (await db.execute(select(OfficialConnection).where(
        OfficialConnection.provider.in_(providers), OfficialConnection.status == base.ACTIVE,
        OfficialConnection.workouts_on_at.is_(None)))).scalars().all()
    started = sorted({c.user_id for c in conns if follow(c)})
    if started:
        await db.flush()
    return started

