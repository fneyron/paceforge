"""Coaching › « Envoyer mes séances sur ma montre » (owner, 22 Dec 2026: « et c'est envoyé à la montre ? »): the plan's
sessions of the next WINDOW_DAYS days as structured workouts in the athlete's COROS calendar, through the link they
already have (COROS's MCP server, app/services/coros).

Why a week ahead (owner, 25 Dec 2026: « Les séances ne sont pas envoyé à la montre »): a watch takes COROS's calendar
only when it syncs with the COROS app on the phone. Until that day a session left on its own morning at 5:00: at COROS,
but not on the watch of an athlete who had not opened the COROS app since. Sent ahead, any sync of the week brings it.

COROS lets PaceForge create a scheduled workout and rewrite it on its day, never move nor delete it. So a record
(watch_workouts, provider « coros », workout_id = COROS's idInPlan) is a place on a day: a session that moves leaves its
place, taken by the session that comes to that day, else rewritten as « Repos » (`BLANK`), and rewritten again when a
session comes back. The same for a session cancelled and a plan stopped. Off, the switch sends nothing more and what was
sent stays at COROS.

Who: an athlete with Coaching, a usable COROS link and the switch on in Coaching › « Modifier mon plan »
(coros_connections.workouts_on_at, off by default: COROS's consent page never spoke of writing).

When (`run`, every ten minutes, beat: paceforge.coros_workouts): from FIRST_HOUR to LAST_HOUR on the athlete's clock.
The first round of the day reads the plan as its page would, then sends; it also compares each payload again (a new
maximum heart rate). A session on a day marked « Indispo » is sent like any other: the athlete may well run it (owner,
23 Dec 2026). A session that changes is rewritten; one done is never touched.

Never twice: the record is committed before the call, and the day's calendar is read before creating: a session of the
same name already there is taken as sent. A workout the athlete deleted in the COROS app is not put back. A failure
waits RETRY, and never touches the sync's state.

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
WINDOW_DAYS = 7  # today included; what COROS's own partners (V.O2) keep ahead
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

# what a place without a session says: COROS has no way to remove it
BLANK = {"sportType": RUNNING, "courseName": "Repos",
         "courseDescription": "La séance prévue ce jour a été déplacée ou annulée dans PaceForge.",
         "sections": [{"sectionType": TRAINING, "targetType": OPEN}]}
BLANK_HASH = "blank"  # its source_hash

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
        # … or off the easy running that comes before it (a weekly session's: coaching_plan.fitted)
        if last_rest and (section["sectionType"] == COOLDOWN or step["intensity"] == "ACTIVE") \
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


def _coming(rows, today: date) -> list:
    last = today + timedelta(days=WINDOW_DAYS - 1)
    return sorted((r for r in rows if today <= r.day <= last and _sendable(r)), key=lambda r: (r.day, r.id))


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _due(record: WatchWorkout | None, source: str, now: datetime) -> bool:
    if record is None:
        return True
    if record.workout_id == LEFT:
        return False
    if not record.payload_hash:  # a try that did not end
        return now - _utc(record.updated_at) >= RETRY
    return record.source_hash != source


class _Busy(Exception):
    """Another worker is sending the same session."""


async def _places(db: AsyncSession, records: list[WatchWorkout], rows, today: date) -> tuple[dict, list]:
    """The places still held, by session, and those a session left (moved, cancelled, its plan stopped) from today on.
    One of no use any more (a day behind, never made, no longer ours) is forgotten."""
    from app.services import coaching as co

    by_id = {r.id: r for r in rows}
    held, free = {}, []
    for w in records:
        row = by_id.get(w.session_id) if w.session_id is not None else None
        if row is not None and row.day == w.day and (_sendable(row) or row.status == co.DONE):
            held[row.id] = w
        elif w.day >= today and w.workout_id > 0:
            w.session_id = None
            free.append(w)
        elif row is not None:
            await db.delete(w)
    await db.flush()  # the sessions let go before another place takes them (one place per session)
    return held, free


async def send(db: AsyncSession, user: User, now: datetime | None = None) -> int:
    """One athlete's coming sessions brought in step at COROS; how many were created or rewritten. Commits."""
    from app import features
    from app.services import coaching as co
    from app.services import health_consent

    now, user_id = now or datetime.now(UTC), user.id
    conn = await coros.connection_for(db, user_id)
    if conn is None or conn.workouts_on_at is None or conn.needs_reauth or not coros.tokens_readable(conn) \
            or not features.coaching_for(user) or not health_consent.given(user):
        return 0
    c = await co.clock(db, user, now)
    if not FIRST_HOUR <= c.now.astimezone(c.zone).hour < LAST_HOUR:
        return 0
    plan = await co.get_plan(db, user_id)
    rows = list(await co.sessions_of(db, plan)) if plan is not None else []
    records = await _records(db, user_id)
    seen = {w.id for w in records if _utc(w.updated_at).astimezone(c.zone).date() == c.today}
    first = not seen
    if plan is not None and first and _coming(rows, c.today):  # the day's first sending: the plan as its page reads it
        await co.sync(db, plan, user, c.now)
        await db.commit()
        rows = list(await co.sessions_of(db, plan))
        records = await _records(db, user_id)

    held, free = await _places(db, records, rows, c.today)
    chosen = _coming(rows, c.today)
    due = [(r, held.get(r.id)) for r in chosen
           if first or _due(held.get(r.id), watch_targets.source_hash(r), now)]
    if first:  # said read today, whatever becomes of them; a try that did not end keeps its own hour
        for w in held.values():
            if w.payload_hash:
                w.updated_at = now
        due = [(r, w) for r, w in due if w is None or (w.workout_id != LEFT and (
            w.payload_hash or _due(w, "", now)))]
    await db.commit()
    if not due and not any(_due(w, BLANK_HASH, now) for w in free):
        return 0

    goal = await co.goal_light(db, plan) if plan is not None else None
    reference, critical = await watch_targets.targets_of(db, user) if due else (None, None)
    work = []
    for row, record in due:
        if record is None:  # the place another session left on that day
            record = next((w for w in free if w.day == row.day), None)
            if record is not None:
                free.remove(record)
        work.append((record, row.day, row.id, watch_targets.source_hash(row),
                     course(row, reference=reference, critical=critical, goal=goal)))
    work += [(w, w.day, None, BLANK_HASH, BLANK) for w in free if _due(w, BLANK_HASH, now)]
    sent = 0
    async with coros.http_client() as client:
        api = _Api(db, conn, client)
        try:
            for record, day, session_id, source, payload in work:
                sent += await _put(db, api, user_id, record, day, session_id, source, payload, now)
        except _Busy:
            pass  # the other worker's round; the next one sees what is left
        except (coros.CorosAuthError, coros.CorosKeyError, coros.McpUnauthorized) as e:
            await db.rollback()  # the sync says « à reconnecter » when it meets it
            logger.info("COROS watch: the link of user %d is not usable (%s)", user_id, e)
        except (coros.CorosError, httpx.HTTPError) as e:
            await db.rollback()  # the record stays « not ended »: tried again after RETRY, the others at the next round
            logger.warning("COROS watch: a session of user %d not sent: %r", user_id, e)
        finally:
            await api.close()
    return sent


async def _put(db: AsyncSession, api: _Api, user_id: int, record: WatchWorkout | None, on: date, session_id: int | None,
               source: str, payload: dict, now: datetime) -> int:
    """One place filled, created or rewritten: 1, or 0 when there was nothing to do at COROS."""
    said = digest(payload)
    if record is None:
        record = WatchWorkout(user_id=user_id, provider=PROVIDER, workout_id=PENDING, day=on, payload_hash="")
        db.add(record)
    same = record.workout_id > 0 and record.payload_hash == said
    record.session_id, record.source_hash, record.updated_at = session_id, source, now
    if not same:
        record.payload_hash = ""
    try:
        await db.commit()  # before the call: a crash or another worker never sends it a second time blindly
    except IntegrityError:
        await db.rollback()
        raise _Busy from None
    if same:
        return 0

    day, changed = on.strftime("%Y%m%d"), 1
    if record.workout_id == PENDING:
        listed = await api.call("queryTrainingSchedule", {"startDate": day, "endDate": day})
        known = set((await db.scalars(select(WatchWorkout.workout_id).where(
            WatchWorkout.user_id == user_id, WatchWorkout.provider == PROVIDER, WatchWorkout.day == on))).all())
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
    record.payload_hash = said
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


async def offered(db: AsyncSession, user: User, rows, today: date) -> set[int]:
    """Today's sessions whose detail proposes to turn the sending on: the switch off, the link usable. Nothing is said
    while it is on (owner, 23 Dec 2026, of « Part sur ta COROS le matin même »: « pas utile »), as for Garmin, nor to an athlete whose plan already goes to a Garmin."""
    from app.services import health_consent

    mine = {r.id for r in _todays(rows, today)}
    if not mine or not health_consent.given(user):
        return set()
    switch = await offer(db, user)
    if switch is None or switch["on"] or any(c.provider == "garmin" for c in await watch_targets.links(db, user.id)):
        return set()
    return mine


def queue(user_id: int) -> None:
    """The coming sessions right after the switch is turned on (in the worker; the round does it otherwise)."""
    try:
        from app.tasks.coros_sync import coros_workouts

        coros_workouts.apply_async(args=[user_id], retry=False)
    except Exception:
        logger.exception("COROS watch: the sending could not be queued for user %d", user_id)
