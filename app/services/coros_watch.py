"""Coaching › « Envoyer mes séances sur ma montre » (owner, 22 Dec 2026: « et c'est envoyé à la montre ? », then « Oui je
pense que c'est le mieux » to sending the day's session each morning): today's planned session as a structured workout
in the athlete's COROS calendar, through the link they already have (COROS's MCP server, app/services/coros).

Why today's only, when Garmin gets two weeks (services/watch_targets): COROS lets PaceForge create a scheduled workout
and rewrite it on its day, never move nor delete it. A plan that moves would leave wrong sessions behind on the watch.

Who: an athlete with Coaching, a usable COROS link and the switch on in Réglages (coros_connections.workouts_on_at, off
by default: COROS's consent page never spoke of writing). Off, nothing is sent; what was sent stays at COROS.

When (`run`, every ten minutes, beat: paceforge.coros_workouts): from FIRST_HOUR to LAST_HOUR on the athlete's clock.
The first round of the day reads the plan as its page would, then sends. A session still on a day marked « Indispo »
is sent like any other: it is today's, and the athlete may well run it (owner, 23 Dec 2026). A session that changes
later in the day (lightened, edited) is rewritten; one moved away gives its place to the session that replaces it, else
it stays: COROS cannot remove it. A session done is never touched.

Never twice: the record (watch_workouts, provider « coros », workout_id = COROS's idInPlan) is committed before the
call, and the day's calendar is read before creating: a session of the same name already there is taken as sent. A
workout the athlete deleted in the COROS app is not put back. A failure waits RETRY, and never touches the sync's state.

The mapping (`course`) is Garmin's (connectors/garmin_training.steps: the same steps, the plan's own targets, nothing
computed here), said COROS's way: durations in seconds, a pace range in s/km (threshold and « vite » efforts), else the
heart-rate range in bpm, else no target. COROS runs the recovery after the last effort too: it is taken off the
cool-down, so the session keeps its length. A race is not sent: its day is not a workout.
"""
import hashlib
import json
import logging
import math
import re
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import garmin_training as gt
from app.models.coros import CorosConnection
from app.models.official_connection import WatchWorkout
from app.models.user import User
from app.services import coros, watch_targets

logger = logging.getLogger(__name__)

PROVIDER = "coros"
FIRST_HOUR, LAST_HOUR = 5, 22  # choix pratique: before an early run; past 22:00 today's session no longer matters
RETRY = timedelta(hours=1)  # after a failure
PENDING, LEFT = 0, -1  # workout_id: not known at COROS yet; no longer ours to change
RUNNING, CYCLING = 1, 2  # sportType
WARMUP, TRAINING, RECOVERY, COOLDOWN = 1, 2, 3, 4  # sectionType
BY_TIME, OPEN = 2, 4  # targetType
BY_HEART_RATE, BY_PACE = 1, 2  # intensityType
SECTION = {"WARMUP": WARMUP, "COOLDOWN": COOLDOWN, "RECOVERY": RECOVERY}
MAX_REPEATS = 20
BPM, PACE_S = (30, 240), (120, 1499)  # what COROS accepts
SHORTEST_COOLDOWN_S = 180  # choix pratique: the last recovery is taken off a cool-down that keeps 3 min at least

_ID = re.compile(r"idInPlan:\s*(\d+)")
_EDITABLE = re.compile(r"^Editable via MCP:\s*yes", re.M | re.I)
_NOT_THERE = "No standalone scheduled workout"


# ── the mapping ─────────────────────────────────────────────────────────────

def _intensity(step: dict) -> dict:
    low, high = step.get("targetValueLow"), step.get("targetValueHigh")
    if not low or not high:
        return {}
    if step["targetType"] == "PACE":  # metres per second, the slow one first
        kind, start, end, (least, most) = BY_PACE, round(1000 / high), round(1000 / low), PACE_S
    else:
        kind, start, end, (least, most) = BY_HEART_RATE, math.floor(low), math.ceil(high), BPM
    if not least <= start <= end <= most:
        return {}
    return {"intensityType": kind, "intensityValueStart": start, "intensityValueEnd": end}


def _section(step: dict) -> dict:
    seconds = int(step.get("durationValue") or 0)
    aim = {"targetType": BY_TIME, "targetValue": seconds} if seconds else {"targetType": OPEN}
    return {"sectionType": SECTION.get(step["intensity"], TRAINING), **aim, **_intensity(step)}


def course(row, *, reference: float | None, critical=None, goal=None) -> dict:
    """The COROS course of a session (see the module's docstring)."""
    from app.services import coaching_plan as cp

    bike = cp.is_bike(row.structure)
    if bike:
        critical = None  # a ride has no pace
    sections: list[dict] = []
    last_rest = 0
    for step in gt.steps(row, reference=reference, critical=critical, goal=goal, pace_on=not bike):
        if step["type"] == "WorkoutRepeatStep":
            sets, left = [_section(s) for s in step["steps"]], int(step["repeatValue"])
            while left > 0:
                sections.append({"intervalGroup": True, "repeats": min(left, MAX_REPEATS), "sets": sets})
                left -= MAX_REPEATS
            last_rest = sets[-1].get("targetValue", 0) if sets[-1]["sectionType"] == RECOVERY else 0
            continue
        section = _section(step)
        if last_rest and section["sectionType"] == COOLDOWN \
                and section.get("targetValue", 0) - last_rest >= SHORTEST_COOLDOWN_S:
            section["targetValue"] -= last_rest
        last_rest = 0
        sections.append(section)
    name = gt.name(row, goal)
    return {"sportType": CYCLING if bike else RUNNING, "courseName": name,
            "courseDescription": gt.description(row, reference=reference, critical=critical, goal=goal) or name,
            "sections": sections}


def digest(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ── COROS's answers ─────────────────────────────────────────────────────────

def id_of(text: str) -> int | None:
    found = _ID.search(text or "")
    return int(found[1]) if found else None


def ids_named(text: str, name: str) -> list[int]:
    """The idInPlan of each workout called `name` in queryTrainingSchedule's text (its name on a line of its own, its
    idInPlan a few lines below, a blank line between two workouts)."""
    out, inside = [], False
    for line in (x.strip() for x in (text or "").splitlines()):
        if line == name:
            inside = True
        elif not line:
            inside = False
        elif inside and (found := _ID.match(line)):
            out.append(int(found[1]))
            inside = False
    return out


class _Api:
    """The write tools on one link: one MCP session, the token refreshed once on a 401."""

    def __init__(self, db: AsyncSession, conn: CorosConnection, client: httpx.AsyncClient):
        self.db, self.conn, self.client = db, conn, client
        self.mcp: coros.McpSession | None = None

    async def _open(self, rejected: str | None = None) -> coros.McpSession:
        token = await coros.access_token(self.db, self.conn, self.client, rejected=rejected)
        self.mcp = coros.McpSession(self.client, self.conn.resource_url, token)
        await self.mcp.initialize()
        return self.mcp

    async def call(self, tool: str, arguments: dict) -> str:
        for attempt in (1, 2):
            try:
                return await (self.mcp or await self._open()).call_tool(tool, arguments)
            except coros.McpUnauthorized:  # refused before anything was done: safe to ask again
                rejected = self.mcp.token if self.mcp else None
                self.mcp = None
                if attempt == 2:
                    raise
                await self._open(rejected)
        raise AssertionError("unreachable")

    async def close(self) -> None:
        if self.mcp is not None:
            await self.mcp.close()


# ── the sending ─────────────────────────────────────────────────────────────

async def _records(db: AsyncSession, user_id: int) -> list[WatchWorkout]:
    return list((await db.scalars(select(WatchWorkout).where(
        WatchWorkout.user_id == user_id, WatchWorkout.provider == PROVIDER).order_by(WatchWorkout.id))).all())


def _sendable(row) -> bool:
    from app.services import coaching as co
    from app.services import coaching_plan as cp

    return row.id is not None and row.status == co.PLANNED and row.kind != cp.RACE


def _todays(rows, today: date) -> list:
    return [r for r in rows if r.day == today and _sendable(r)]


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _due(record: WatchWorkout | None, row, today: date, now: datetime) -> bool:
    if record is None or record.day != today:
        return True
    if record.workout_id == LEFT:
        return False
    if not record.payload_hash:  # a try that did not end
        return now - _utc(record.updated_at) >= RETRY
    return record.source_hash != watch_targets.source_hash(row)


async def send(db: AsyncSession, user: User, now: datetime | None = None) -> int:
    """One athlete's sessions of the day brought in step at COROS; how many were created or rewritten. Commits."""
    from app import features
    from app.services import coaching as co
    from app.services import health_consent

    now, user_id = now or datetime.now(UTC), user.id
    conn = await coros.connection_for(db, user_id)
    if conn is None or conn.workouts_on_at is None or conn.needs_reauth or not coros.tokens_readable(conn) \
            or not features.coaching_for(user) or not health_consent.given(user):
        return 0
    c = await co.clock(db, user, now)
    plan = await co.get_plan(db, user.id)
    if plan is None or not FIRST_HOUR <= c.now.astimezone(c.zone).hour < LAST_HOUR:
        return 0
    chosen = _todays(await co.sessions_of(db, plan), c.today)
    records = await _records(db, user.id)
    if chosen and not any(w.day == c.today for w in records):  # the day's first sending: the plan as its page reads it
        await co.sync(db, plan, user, c.now)
        await db.commit()
        chosen = _todays(await co.sessions_of(db, plan), c.today)
    by_session = {w.session_id: w for w in records if w.session_id is not None}
    due = [r for r in chosen if _due(by_session.get(r.id), r, c.today, now)]
    if not due:
        return 0

    goal = await co.goal_light(db, plan)
    reference, critical = await watch_targets.targets_of(db, user)
    here = {r.id for r in chosen}
    done = {r.id for r in await co.sessions_of(db, plan) if r.status == co.DONE}
    free = [w for w in records if w.day == c.today and w.workout_id > 0 and w.session_id not in here | done]
    sent = 0
    async with coros.http_client() as client:
        api = _Api(db, conn, client)
        try:
            for row in due:
                payload = course(row, reference=reference, critical=critical, goal=goal)
                record = by_session.get(row.id)
                if (record is None or record.day != c.today) and free:  # the place of a session moved away today
                    if record is not None:
                        await db.delete(record)
                        await db.flush()
                    record = free.pop(0)
                    record.session_id = row.id
                sent += await _put(db, api, user_id, row, record, payload, c.today, now)
        except (coros.CorosAuthError, coros.CorosKeyError, coros.McpUnauthorized) as e:
            await db.rollback()  # the sync says « à reconnecter » when it meets it
            logger.info("COROS watch: the link of user %d is not usable (%s)", user_id, e)
        except (coros.CorosError, httpx.HTTPError) as e:
            await db.rollback()  # the record stays « not ended »: tried again after RETRY
            logger.warning("COROS watch: today's session of user %d not sent: %r", user_id, e)
        finally:
            await api.close()
    return sent


async def _put(db: AsyncSession, api: _Api, user_id: int, row, record: WatchWorkout | None, payload: dict, today: date,
               now: datetime) -> int:
    """One session created, or rewritten where it already is: 1, or 0 when there was nothing to do at COROS."""
    if record is None:
        record = WatchWorkout(user_id=user_id, provider=PROVIDER, session_id=row.id, workout_id=PENDING)
        db.add(record)
    elif record.day != today:  # sent another day, then moved here: that one stays there
        record.workout_id = PENDING
    record.day, record.payload_hash, record.updated_at = today, "", now
    record.source_hash = watch_targets.source_hash(row)
    try:
        await db.commit()  # before the call: a crash or another worker never sends it a second time blindly
    except IntegrityError:
        await db.rollback()
        return 0

    day, changed = today.strftime("%Y%m%d"), 1
    if record.workout_id == PENDING:
        listed = await api.call("queryTrainingSchedule", {"startDate": day, "endDate": day})
        known = set((await db.scalars(select(WatchWorkout.workout_id).where(
            WatchWorkout.user_id == user_id, WatchWorkout.provider == PROVIDER, WatchWorkout.day == today))).all())
        there = [i for i in ids_named(listed, payload["courseName"]) if i not in known]
        if there:
            record.workout_id, changed = there[0], 0
        else:
            made = id_of(await api.call("createScheduledWorkout", {"date": day, "course": payload}))
            if made is None:  # an answer without its id: the calendar is read at the next try
                raise coros.CorosError("COROS n'a pas donné l'identifiant de la séance.")
            record.workout_id = made
    else:
        place = {"date": day, "idInPlan": record.workout_id}
        try:
            detail = await api.call("queryScheduledWorkoutDetails", place)
        except coros.ToolError as e:
            if _NOT_THERE not in str(e):
                raise
            detail = ""  # deleted by the athlete in the COROS app
        if _EDITABLE.search(detail):
            answer = await api.call("updateScheduledWorkout", {**place, "course": payload})
            record.workout_id = id_of(answer) or record.workout_id
        else:
            record.workout_id, changed = LEFT, 0
    record.payload_hash = digest(payload)
    await db.commit()
    return changed


async def run(db: AsyncSession, now: datetime | None = None) -> int:
    """The round: every athlete with the switch on; a failure never stops the others. How many sessions were sent."""
    ids = (await db.scalars(select(CorosConnection.user_id).where(
        CorosConnection.workouts_on_at.is_not(None), CorosConnection.needs_reauth.is_(False))
        .order_by(CorosConnection.user_id))).all()
    sent = had = 0
    for user_id in ids:
        try:
            user = await db.get(User, user_id)
            if user is not None:
                sent += await send(db, user, now)
                had += 1
        except Exception:
            await db.rollback()
            logger.exception("COROS watch: the sending failed for user %d", user_id)
    # said each time: « nothing sent » alone does not tell a switch off from a day without a session
    logger.info("COROS watch: %d athlete(s) with the switch on, %d read, %d session(s) sent", len(ids), had, sent)
    return sent


# ── the switch, and what the pages show ─────────────────────────────────────

async def offer(db: AsyncSession, user: User) -> dict | None:
    """Réglages' switch: None without Coaching or a usable COROS link."""
    from app import features

    if not features.coaching_for(user):
        return None
    conn = await coros.connection_for(db, user.id)
    if conn is None or conn.needs_reauth or not coros.tokens_readable(conn):
        return None
    return {"on": conn.workouts_on_at is not None}


async def turn(db: AsyncSession, user: User, on: bool) -> bool:
    """The athlete's switch; True when the sending has just started (the caller queues it, once committed)."""
    conn = await coros.connection_for(db, user.id)
    if conn is None or on == (conn.workouts_on_at is not None):
        return False
    conn.workouts_on_at = datetime.now(UTC) if on else None
    return on


async def forget(db: AsyncSession, user_id: int) -> None:
    """The link removed: what was sent stays in the athlete's COROS calendar, forgotten here."""
    await db.execute(delete(WatchWorkout).where(WatchWorkout.user_id == user_id, WatchWorkout.provider == PROVIDER))


async def shown(db: AsyncSession, user: User, rows, c) -> dict[int, str] | None:
    """What each coming session says of the watch, on the athlete's own page at `c` (coaching.Clock): « sent » (COROS
    holds it as the plan has it now), « soon » (today's, it leaves at the next round), « late » (a sending that did not
    end: tried again), « morning » (it leaves the morning of its day), « off » (the switch is off). None when nothing
    can be sent; nothing for a session COROS no longer lets us change, nor for today's once the day's sending is over."""
    from app.services import health_consent

    offered = await offer(db, user)
    if offered is None or not health_consent.given(user):
        return None
    hour = c.now.astimezone(c.zone).hour
    coming = [r for r in rows if r.day >= c.today and _sendable(r)]
    if not offered["on"]:
        return {r.id: "off" for r in coming}
    records = {w.session_id: w for w in await _records(db, user.id) if w.day == c.today}
    out = {}
    for row in coming:
        record = records.get(row.id)
        if row.day > c.today or (record is None and hour < FIRST_HOUR):
            out[row.id] = "morning"
        elif record is not None and record.payload_hash and record.source_hash == watch_targets.source_hash(row):
            if record.workout_id > 0:
                out[row.id] = "sent"
        elif FIRST_HOUR <= hour < LAST_HOUR and (record is None or record.workout_id != LEFT):
            out[row.id] = "late" if record is not None and not record.payload_hash else "soon"
    return out


def queue(user_id: int) -> None:
    """Today's session right after the switch is turned on (in the worker; the round does it otherwise)."""
    try:
        from app.tasks.coros_sync import coros_workouts

        coros_workouts.apply_async(args=[user_id], retry=False)
    except Exception:
        logger.exception("COROS watch: the sending could not be queued for user %d", user_id)
