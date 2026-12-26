"""Coaching › « Envoyer mes séances sur ma montre » (owner, 22 Dec 2026: « et c'est envoyé à la montre ? »): the plan's
coming weeks as a training plan named « PaceForge » in the athlete's COROS calendar, through the link they already have
(COROS's MCP server, app/services/coros).

Why weeks ahead (owner, 25 Dec 2026: « Les séances ne sont pas envoyé à la montre »): a watch takes COROS's calendar
only when it syncs with the COROS app on the phone. Until that day a session left on its own morning at 5:00: at COROS,
but not on the watch of an athlete who had not opened the COROS app since. Sent ahead, any sync brings it.

Why a plan and not workouts put on their days (owner, the same day, « Oui, un plan PaceForge dans COROS »): COROS never
lets PaceForge remove a workout alone on a day, but a plan's day can be cleared. A session that moves leaves its day.
The price: a watch holds one COROS plan at a time, so another one in progress is said on the switch (`offer`).

COROS's rules (its tools' own descriptions, tried for real on 25 Dec 2026): a plan is 4 to 16 natural weeks, ends on a
Sunday, starts within 14 days, and its last week holds a workout; an update names the days it replaces, a rest entry
clears one, a day with a workout done is kept. So the plan covers this week and the next three, is made longer each
week, and another one follows it after 16. Without a session to put in the last week (a plan stopped, a race close),
one line says it is the end (`END`).

Who: an athlete with Coaching, a usable COROS link and the switch on in Coaching › « Modifier mon plan »
(coros_connections.workouts_on_at, off by default: COROS's consent page never spoke of writing). Off, nothing more is
sent and what was sent stays at COROS. A plan the athlete quit, deleted or rearranged in the COROS app can no longer be
written: the switch goes off and says why, it is never made again behind their back.

When (`run`, every ten minutes, beat: paceforge.coros_workouts): from FIRST_HOUR to LAST_HOUR on the athlete's clock,
and only when the sessions changed (`_gate`: once a day at least, a new maximum heart rate). The first round of the day
reads the plan as its page would. A session on a day marked « Indispo » is sent like any other: the athlete may well run
it (owner, 23 Dec 2026). A day behind, or with a session done, is never touched.

What is remembered (coros_connections.workouts_plan): the plans still running (id, first day, weeks, the hash of each
day sent). Never twice: one worker at a time (`claim`), and the plans at COROS are read before one is made, a
« PaceForge » already there taken back (an answer lost, a link made again). A failure waits RETRY, and never touches the
sync's state.

The mapping (`course`) is Garmin's (connectors/garmin_training.steps: the same steps, the plan's own targets, nothing
computed here), said COROS's way: durations in seconds (an effort written as a distance: in metres), a pace range in s/km
(threshold and « vite » efforts, a pace typed for an effort), else the heart-rate range in bpm, else no target. COROS runs the recovery after the last effort too: it is taken off the
cool-down, so the session keeps its length. A race is not sent: its day is not a workout.
"""
import hashlib
import json
import logging
import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import garmin_training as gt
from app.models.coros import CorosConnection
from app.models.official_connection import WatchWorkout
from app.models.user import User
from app.services import coros, watch_targets

logger = logging.getLogger(__name__)

PROVIDER = "coros"
FIRST_HOUR, LAST_HOUR = 5, 22  # choix pratique: before an early run; past 22:00 today's session no longer matters
PLAN_NAME = "PaceForge"  # how a plan of ours is found again at COROS
MIN_WEEKS, MAX_WEEKS = 4, 16  # COROS's
START_WITHIN = timedelta(days=14)  # COROS's: a plan starts within two weeks
CLAIM_TTL = timedelta(minutes=10)
LOOK_AGAIN = timedelta(hours=1)  # another plan in progress: still there?
RETRY = timedelta(hours=1)  # after a failure
ALERT_AFTER = 3  # choix pratique: tries failed in a row before the owner is told
RUNNING, CYCLING, REST = 1, 2, 4  # sportType
WARMUP, TRAINING, RECOVERY, COOLDOWN = 1, 2, 3, 4  # sectionType
BY_DISTANCE, BY_TIME, OPEN = 1, 2, 4  # targetType (a distance: in metres)
BY_HEART_RATE, BY_PACE = 1, 2  # intensityType
SECTION = {"WARMUP": WARMUP, "COOLDOWN": COOLDOWN, "RECOVERY": RECOVERY}
MAX_REPEATS = 20
BPM, PACE_S = (30, 240), (120, 1499)  # what COROS accepts
SHORTEST_COOLDOWN_S = 180  # choix pratique: the last recovery is taken off a cool-down that keeps 3 min at least

CLEARED = {"sportType": REST, "courseName": "Repos", "courseDescription": "Pas de séance ce jour.", "sections": []}
END = {"sportType": RUNNING, "courseName": "Fin du plan PaceForge",
       "courseDescription": "Rien à faire ce jour. La suite s'écrit dans PaceForge.",
       "sections": [{"sectionType": TRAINING, "targetType": OPEN}]}
OVERVIEW = "Tes séances PaceForge. Elles suivent ton plan : change-les dans PaceForge, pas ici."
UNKNOWN = "?"  # the hash of a day of a plan taken back: written again whatever it holds

_MADE = re.compile(r"^Plan ID:\s*(\d+)", re.M)
_UPDATED = "updated successfully"
_ENTRY = re.compile(r"^\d+\. (?P<name>.*?) \[[^\]]*\] \[[^\]]*\]\s*$", re.M)
_DATES = re.compile(r"Dates:\s*(\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)")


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
    if seconds and step.get("durationType") == "DISTANCE":  # an effort written as a distance (« 8 × 600 m »)
        aim = {"targetType": BY_DISTANCE, "targetValue": seconds}
    return {"sectionType": SECTION.get(step["intensity"], TRAINING), **aim, **_intensity(step)}


def course(row, *, reference: float | None, critical=None, goal=None) -> dict:
    """The COROS course of a session (see the module's docstring)."""
    from app.services import coaching_plan as cp

    bike = cp.is_bike(row.structure)
    if bike:
        critical = None  # a ride has no pace
    sections: list[dict] = []
    last_rest = 0
    for step in gt.steps(row, reference=reference, critical=critical, goal=goal, pace_on=not bike,
                         by_distance=True):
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


def digest(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ── COROS's answers ─────────────────────────────────────────────────────────

@dataclass
class Listed:
    """A plan in progress as queryTrainingPlanLibrary tells it."""
    id: str
    name: str
    start: date
    end: date
    ours: bool  # an execution PaceForge may write


def listed(text: str) -> list[Listed]:
    found, out = list(_ENTRY.finditer(text or "")), []
    for i, m in enumerate(found):
        block = text[m.end():found[i + 1].start() if i + 1 < len(found) else len(text)]
        ident, dates = re.search(r"Plan ID:\s*(\d+)", block), _DATES.search(block)
        if ident and dates:
            out.append(Listed(ident[1], m["name"].strip(), date.fromisoformat(dates[1]), date.fromisoformat(dates[2]),
                              "Record role: execution" in block and bool(re.search(r"Editable via MCP:\s*yes", block))))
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

def _sendable(row) -> bool:
    from app.services import coaching as co
    from app.services import coaching_plan as cp

    return row.id is not None and row.status == co.PLANNED and row.kind != cp.RACE


def _todays(rows, today: date) -> list:
    return [r for r in rows if r.day == today and _sendable(r)]


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _end(plan: dict) -> date:
    return _monday(date.fromisoformat(plan["start"])) + timedelta(weeks=plan["weeks"], days=-1)


def _week(start: date, day: date) -> int:
    """The plan's week a day is in, from 1."""
    return (day - _monday(start)).days // 7 + 1


def _phase(start: date, weeks: int) -> dict:
    end = _monday(start) + timedelta(weeks=weeks, days=-1)
    return {"periodization": [{"phaseType": 2, "startDate": _number(start), "endDate": _number(end),
                               "durationWeeks": weeks}]}


def _number(d: date) -> int:
    return int(d.strftime("%Y%m%d"))


def _length(start: date, days, today: date, kept=()) -> tuple[int, bool]:
    """(the plan's weeks, whether its last one lacks a workout). `days`: those with a session to come; `kept`: the
    days behind that have one. Four weeks from this one, fewer when nothing fills the last."""
    here = _week(start, max(today, start))
    most = min(MAX_WEEKS, here + MIN_WEEKS - 1)
    inside = [_week(start, d) for d in days if d >= start and _week(start, d) <= most]
    weeks = max(MIN_WEEKS, here, max(inside, default=0))
    return weeks, weeks not in {*inside, *(_week(start, d) for d in kept)}


def _gate(rows, today: date) -> str:
    """What decides that nothing changed since the last sending, without computing any target."""
    return digest([today.isoformat(), sorted((r.day.isoformat(), r.id, watch_targets.source_hash(r))
                                             for r in rows if r.day >= today)])


async def claim(db: AsyncSession, conn_id: int, now: datetime) -> bool:
    res = await db.execute(update(CorosConnection).where(
        CorosConnection.id == conn_id, or_(CorosConnection.workouts_claimed_at.is_(None),
                                           CorosConnection.workouts_claimed_at < now - CLAIM_TTL),
    ).values(workouts_claimed_at=now).execution_options(synchronize_session=False))
    await db.commit()
    return getattr(res, "rowcount", 0) == 1


async def release(db: AsyncSession, conn_id: int) -> None:
    await db.execute(update(CorosConnection).where(CorosConnection.id == conn_id).values(
        workouts_claimed_at=None).execution_options(synchronize_session=False))
    await db.commit()


def _since(text: str | None, now: datetime) -> timedelta:
    return now - datetime.fromisoformat(text) if text else timedelta.max


async def send(db: AsyncSession, user: User, now: datetime | None = None) -> int:
    """One athlete's coming sessions brought in step at COROS; how many days were written. Commits."""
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
    state = dict(conn.workouts_plan or {})
    if state.get("failed_at") and _since(state["failed_at"], now) < RETRY:
        return 0
    plan = await co.get_plan(db, user_id)
    rows = list(await co.sessions_of(db, plan)) if plan is not None else []
    look = state.get("looked_on") != c.today.isoformat() or (
        bool(state.get("other")) and _since(state.get("looked_at"), now) >= LOOK_AGAIN)
    if state.get("gate") == _gate(rows, c.today) and not look:
        return 0
    if not rows and not state.get("plans"):
        return 0
    conn_id = conn.id
    if not await claim(db, conn_id, now):
        return 0
    try:
        await db.refresh(conn)
        state = dict(conn.workouts_plan or {})
        if plan is not None and rows and state.get("looked_on") != c.today.isoformat():
            await co.sync(db, plan, user, c.now)  # the day's first sending: the plan as its page reads it
            await db.commit()
            rows = list(await co.sessions_of(db, plan))
        return await _bring(db, user, conn, state, plan, rows, c.today, now, look)
    finally:
        await release(db, conn_id)


async def _bring(db: AsyncSession, user: User, conn: CorosConnection, state: dict, plan, rows, today: date,
                 now: datetime, look: bool) -> int:
    user_id = user.id

    async def keep(**changes) -> None:
        state.update(changes)
        conn.workouts_plan = {**state, "plans": [dict(p) for p in state.get("plans", [])]}  # a new object: seen changed
        await db.commit()

    state["plans"] = [dict(p) for p in state.get("plans", []) if _end(p) >= today]
    wrote = 0
    try:
        days = await _days(db, user, plan, rows, today)
        async with coros.http_client() as client:
            api = _Api(db, conn, client)
            try:
                if look:
                    there = listed(await api.call("queryTrainingPlanLibrary", {"statusList": [1]}))
                    mine = {p["id"]: p for p in state["plans"]}
                    if any(i not in {x.id for x in there if x.ours} for i in mine):
                        return await _taken(db, conn, user_id)
                    last = max((_end(p) for p in state["plans"]), default=today - timedelta(days=1))
                    for x in there:
                        if x.ours and x.name == PLAN_NAME and x.id not in mine and x.end > last:  # taken back
                            state["plans"].append({"id": x.id, "start": x.start.isoformat(),
                                                   "weeks": _week(x.start, x.end), "days": {
                                d.isoformat(): UNKNOWN for d in _span(max(today, x.start), x.end)}})
                            last = x.end
                    await keep(other=any(x.id not in {p["id"] for p in state["plans"]} and x.start <= today + timedelta(weeks=MIN_WEEKS)
                                         and x.end >= today for x in there),
                               looked_on=today.isoformat(), looked_at=now.isoformat())
                done = {r.day for r in rows if r.status == "done"}
                for one in state["plans"]:
                    n = await _update(api, one, days, done, today)
                    wrote += n
                    if n:
                        await keep()
                made = await _create(db, api, conn, state["plans"], days, today)
                if made is not None:
                    state["plans"].append(made)
                    wrote += len(made["days"])
                await keep(gate=_gate(rows, today), failed_at=None, failures=0)
            finally:
                await api.close()
    except (coros.CorosAuthError, coros.CorosKeyError, coros.McpUnauthorized) as e:
        await db.rollback()  # the sync says « à reconnecter » when it meets it
        logger.info("COROS watch: the link of user %d is not usable (%s)", user_id, e)
    except (coros.CorosError, httpx.HTTPError) as e:
        await db.rollback()
        await db.refresh(conn)
        # looked again at the next try: a plan made whose answer was lost is found, one quit in the COROS app is seen
        kept = conn.workouts_plan or {}
        failures = int(kept.get("failures") or 0) + 1
        conn.workouts_plan = {**kept, "failed_at": now.isoformat(), "failures": failures, "looked_on": None}
        await db.commit()
        # one try an hour: the third in a row is no passing outage, and is mailed once (error_alerts)
        logger.log(logging.ERROR if failures == ALERT_AFTER else logging.WARNING,
                   "COROS watch: the sessions of user %d not sent (try %d): %r", user_id, failures, e)
    return wrote


def _span(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


async def _days(db: AsyncSession, user: User, plan, rows, today: date) -> dict[date, list[dict]]:
    """{day: its courses} of every session still to come that a plan may hold."""
    from app.services import coaching as co

    most = today + START_WITHIN + timedelta(weeks=MIN_WEEKS)
    chosen = sorted((r for r in rows if today <= r.day <= most and _sendable(r)), key=lambda r: (r.day, r.id))
    if not chosen:
        return {}
    goal = await co.goal_light(db, plan)
    reference, critical = await watch_targets.targets_of(db, user)
    out: dict[date, list[dict]] = {}
    for r in chosen:
        out.setdefault(r.day, []).append(course(r, reference=reference, critical=critical, goal=goal))
    return out


async def _taken(db: AsyncSession, conn: CorosConnection, user_id: int) -> int:
    """The plan quit, deleted or rearranged in the COROS app: COROS refuses to write it, the switch goes off."""
    conn.workouts_on_at, conn.workouts_plan = None, {"stopped": True}
    await db.commit()
    logger.info("COROS watch: the plan of user %d was changed in the COROS app, the sending is off", user_id)
    return 0


async def _update(api: _Api, one: dict, days: dict[date, list[dict]], done: set[date], today: date) -> int:
    """A plan already at COROS brought in step, in one call; how many days were written."""
    start, sent = date.fromisoformat(one["start"]), one["days"]
    first = max(today, start)
    past = [date.fromisoformat(d) for d in sent if date.fromisoformat(d) < first or date.fromisoformat(d) in done]
    want = {d: c for d, c in days.items() if d >= first and d not in done}
    weeks, bare = _length(start, want, today, past)
    end = _monday(start) + timedelta(weeks=weeks, days=-1)
    want = {d: c for d, c in want.items() if d <= end}
    if bare and end not in done:
        want[end] = [END]
    changed = {d: c for d, c in want.items() if sent.get(d.isoformat()) != digest(c)}
    gone = [d for d in map(date.fromisoformat, sent) if first <= d <= end and d not in want and d not in done]
    if not changed and not gone and weeks == one["weeks"]:
        return 0
    courses = [{**c, "dayNo": (d - start).days} for d in sorted({*changed, *gone}) for c in changed.get(d, [CLEARED])]
    arguments: dict = {"planInfo": {"planId": one["id"]}, "courseList": courses}
    if weeks != one["weeks"]:
        arguments["planInfo"]["totalWeeks"] = weeks
        arguments["phaseInfo"] = _phase(start, weeks)
    if not courses:
        del arguments["courseList"]
    answer = await api.call("updateTrainingPlan", arguments)
    if _UPDATED not in answer:
        raise coros.CorosError(f"COROS n'a pas pris les séances : {answer[:120]}")
    one["weeks"] = weeks
    one["days"] = {d: h for d, h in sent.items() if date.fromisoformat(d) <= end and date.fromisoformat(d) not in gone}
    one["days"].update({d.isoformat(): digest(c) for d, c in changed.items()})
    return len(changed) + len(gone)


async def _create(db: AsyncSession, api: _Api, conn: CorosConnection, plans: list[dict],
                  days: dict[date, list[dict]], today: date) -> dict | None:
    """The first plan, or the one that follows a plan of 16 weeks, when there is a session to put in it."""
    if plans:
        last = max(plans, key=_end)
        start = _end(last) + timedelta(days=1)
        if last["weeks"] < MAX_WEEKS or start > today + START_WITHIN:
            return None
    else:
        alone = await db.scalar(select(WatchWorkout.id).where(  # today's, sent alone on its day before 25 Dec 2026
            WatchWorkout.user_id == conn.user_id, WatchWorkout.provider == PROVIDER, WatchWorkout.day == today,
            WatchWorkout.workout_id > 0).limit(1))
        start = today + timedelta(days=1) if alone is not None else today
    weeks, bare = _length(start, days, today)
    end = _monday(start) + timedelta(weeks=weeks, days=-1)
    want = {d: c for d, c in days.items() if start <= d <= end}
    if not want:
        return None
    if bare:
        want[end] = [END]
    answer = await api.call("createTrainingPlan", {
        "planInfo": {"planName": PLAN_NAME, "planOverview": OVERVIEW, "planStartDate": _number(start),
                     "totalWeeks": weeks},
        "phaseInfo": _phase(start, weeks),
        "courseList": [{**c, "dayNo": (d - start).days} for d in sorted(want) for c in want[d]]})
    ident = _MADE.search(answer)
    if ident is None:  # the plans are read before the next try
        raise coros.CorosError(f"COROS n'a pas créé le plan : {answer[:120]}")
    return {"id": ident[1], "start": start.isoformat(), "weeks": weeks,
            "days": {d.isoformat(): digest(c) for d, c in want.items()}}


async def run(db: AsyncSession, now: datetime | None = None) -> int:
    """The round: every athlete with the switch on; a failure never stops the others. How many days were written."""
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
    logger.info("COROS watch: %d athlete(s) with the switch on, %d read, %d day(s) written", len(ids), had, sent)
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
    state = conn.workouts_plan or {}
    on = conn.workouts_on_at is not None
    return {"on": on, "other": on and bool(state.get("other")), "stopped": not on and bool(state.get("stopped"))}


async def turn(db: AsyncSession, user: User, on: bool) -> bool:
    """The athlete's switch; True when the sending has just started (the caller queues it, once committed)."""
    conn = await coros.connection_for(db, user.id)
    if conn is None or on == (conn.workouts_on_at is not None):
        return False
    conn.workouts_on_at = datetime.now(UTC) if on else None
    conn.workouts_plan = None  # on again: the plan still at COROS is found and taken back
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
