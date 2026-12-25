"""The coming sessions on the COROS watch (app/services/coros_watch): the mapping of each kind of session, the sending
against a fake COROS MCP server whose answers are the real ones (22 Dec 2026), never twice, the changes of the plan, the
failures, the switch and what the pages say."""
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as N

import httpx
import pytest
from sqlalchemy import select

from app.crypto import encrypt_secret
from app.dependencies import get_current_user
from app.models import CoachingPlan, CoachingSession, User, WatchWorkout
from app.models.coros import CorosConnection
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coros, health_consent, watch_targets
from app.services import coros_watch as cw

NOW = datetime(2026, 12, 8, 6, 9, tzinfo=UTC)
TODAY = NOW.date()
MCP = "https://mcpeu.coros.com/mcp"


class FakeCoros:
    """The MCP server: a calendar, {idInPlan: course}, and the day of each (`days`; today's when not said)."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.calendar: dict[int, dict] = {}
        self.days: dict[int, str] = {}
        self.next = 5
        self.locked: set[int] = set()
        self.lose: set[str] = set()  # tools that do their work, then time out
        self.fail: set[str] = set()  # tools in error
        self.token = "at-1"

    def tools(self) -> list[str]:
        return [name for name, _ in self.calls]

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(200)
        if str(request.url).endswith("/token"):
            self.token = "at-2"
            return httpx.Response(200, json={"access_token": "at-2", "refresh_token": "rt-2", "expires_in": 86400 * 30})
        if request.headers["authorization"] != f"Bearer {self.token}":
            return httpx.Response(401)
        msg = json.loads(request.content)
        if msg["method"] != "tools/call":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": msg.get("id"), "result": {}},
                                  headers={"Mcp-Session-Id": "s"})
        name, args = msg["params"]["name"], msg["params"]["arguments"]
        self.calls.append((name, args))
        text, error = ("COROS API error: busy", True) if name in self.fail else self.answer(name, args)
        if name in self.lose:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": msg["id"], "result": {
            "content": [{"type": "text", "text": json.dumps(text)}], "isError": error}})

    def day_of(self, i: int) -> str:
        return self.days.get(i, TODAY.strftime("%Y%m%d"))

    def names(self) -> dict[str, str]:
        """What the athlete sees: {day: the workout's name}."""
        return {self.day_of(i)[-2:]: c["courseName"] for i, c in self.calendar.items()}

    def answer(self, name, args) -> tuple[str, bool]:
        if name == "queryTrainingSchedule":
            here = {i: c for i, c in self.calendar.items() if self.day_of(i) == args["startDate"]}
            if not here:
                return "No training schedule found.", False
            return "Training Schedule\n========================\n\n2026-12-08\n" + "\n\n".join(
                f"{c['courseName']}\nStandalone workout (scheduled from the workout library)\nidInPlan: {i}\n"
                "Estimated Time: 1:10:00" for i, c in here.items()), False
        if name == "createScheduledWorkout":
            self.next += 1
            self.calendar[self.next], self.days[self.next] = args["course"], args["date"]
            return f"Workout created on {args['date']}: {args['course']['courseName']} (Running).\nidInPlan: {self.next}", False
        i = args["idInPlan"]
        if i not in self.calendar or self.day_of(i) != args["date"]:
            return f"COROS API error: No standalone scheduled workout with idInPlan {i} was found on {args['date']}.", True
        if name == "queryScheduledWorkoutDetails":
            return f"Scheduled Workout Detail\nidInPlan: {i}\nEditable via MCP: {'no' if i in self.locked else 'yes'}", False
        assert name == "updateScheduledWorkout"
        self.calendar[i] = args["course"]
        return f"Scheduled workout updated successfully (full replacement).\nidInPlan: {i}", False


@pytest.fixture
def fake(monkeypatch) -> FakeCoros:
    f = FakeCoros()
    monkeypatch.setattr(coros, "_transport", httpx.MockTransport(f.handler))

    async def targets(db, user):
        return 190, None
    monkeypatch.setattr(watch_targets, "targets_of", targets)

    async def sync(db, plan, user, now=None, **_):
        return None
    monkeypatch.setattr(co, "sync", sync)
    return f


async def _athlete(db, *, on=True, email="stella@x.fr") -> tuple[User, CoachingPlan]:
    user = User(email=email, email_verified=True, firstname="Stella", timezone="UTC", max_heart_rate=190)
    health_consent.record(user)
    db.add(user)
    await db.flush()
    plan = CoachingPlan(user_id=user.id, days="1,3,5,6", long_day=6, base_minutes=120,
                        start_monday=cp.monday_of(TODAY), generated_at=NOW)
    db.add(plan)
    db.add(CorosConnection(user_id=user.id, issuer="https://mcpeu.coros.com", client_id="cid",
                           access_token_encrypted=encrypt_secret("at-1"), refresh_token_encrypted=encrypt_secret("rt-1"),
                           expires_at=datetime.now(UTC) + timedelta(days=30), resource_url=MCP,
                           token_endpoint="https://mcpeu.coros.com/oauth2/token", workouts_on_at=NOW if on else None))
    await db.commit()
    return user, plan


async def _session(db, plan, day=TODAY, kind=cp.FOOTING, minutes=70, structure=None, status=co.PLANNED):
    row = CoachingSession(plan_id=plan.id, user_id=plan.user_id, day=day, auto_day=day, kind=kind, minutes=minutes,
                          structure=structure or cp.default_structure(kind, minutes), status=status, origin="auto",
                          manual=False, pinned=False, seq=0, updated_at=NOW)
    db.add(row)
    await db.commit()
    return row


async def _records(db, user) -> list[WatchWorkout]:
    return list((await db.scalars(select(WatchWorkout).where(WatchWorkout.user_id == user.id)
                                  .order_by(WatchWorkout.id).execution_options(populate_existing=True))).all())


async def _held(db, row) -> bool:
    """COROS holds the session as the plan has it now."""
    w = await db.scalar(select(WatchWorkout).where(WatchWorkout.session_id == row.id))
    return bool(w and w.workout_id > 0 and w.payload_hash and w.source_hash == watch_targets.source_hash(row))


# ── the mapping ─────────────────────────────────────────────────────────────

def _row(kind, minutes, structure=None):
    return N(id=1, kind=kind, minutes=minutes, structure=structure or cp.default_structure(kind, minutes), day=TODAY,
             status=co.PLANNED)


def _seconds(sections) -> int:
    return sum(s["repeats"] * _seconds(s["sets"]) if s.get("intervalGroup") else s["targetValue"] for s in sections)


def test_an_easy_run_is_one_timed_section_with_its_heart_rate():
    c = cw.course(_row(cp.FOOTING, 70), reference=190)
    assert (c["sportType"], c["courseName"]) == (1, "Footing 1h10") and c["courseDescription"]
    assert c["sections"] == [{"sectionType": 2, "targetType": 2, "targetValue": 4200, "intensityType": 1,
                              "intensityValueStart": 114, "intensityValueEnd": 151}]


def test_without_a_maximum_no_intensity_is_sent():
    (section,) = cw.course(_row(cp.FOOTING, 30), reference=None)["sections"]
    assert section == {"sectionType": 2, "targetType": 2, "targetValue": 1800}


def test_intervals_are_a_group_and_the_session_keeps_its_length():
    _k, minutes, structure = cp.quality_session("fartlek", 5)
    warm, group, cool = cw.course(_row(cp.QUALITY, minutes, structure), reference=190)["sections"]
    assert (warm["sectionType"], cool["sectionType"]) == (1, 4)
    assert group["intervalGroup"] is True and group["repeats"] == 5
    assert [(s["sectionType"], s["targetValue"]) for s in group["sets"]] == [(2, 120), (3, 120)]
    assert set(group) == {"intervalGroup", "repeats", "sets"}, "COROS refuses a target on the group itself"
    assert _seconds([warm, group, cool]) == minutes * 60


def test_a_pace_range_is_said_in_seconds_per_km_the_fast_one_first():
    step = {"intensity": "INTERVAL", "durationValue": 480.0, "targetType": "PACE",
            "targetValueLow": 1000 / 250, "targetValueHigh": 1000 / 240}
    assert cw._section(step) == {"sectionType": 2, "targetType": 2, "targetValue": 480, "intensityType": 2,
                                 "intensityValueStart": 240, "intensityValueEnd": 250}


def test_a_target_coros_would_refuse_is_left_out():
    step = {"intensity": "ACTIVE", "durationValue": 60.0, "targetType": "HEART_RATE", "targetValueLow": 200,
            "targetValueHigh": 260}
    assert "intensityType" not in cw._section(step)


def test_the_calendar_is_read_by_name():
    text = ("Training Schedule\n====\n\n2026-12-22\nFooting 1h10\nStandalone workout\nidInPlan: 6\n\n"
            "Footing 1h\nStandalone workout\nidInPlan: 7")
    assert cw.ids_named(text, "Footing 1h10") == [6] and cw.ids_named(text, "Footing 1h") == [7]
    assert cw.ids_named(text, "Fartlek") == [] and cw.ids_named("No training schedule found.", "x") == []


# ── the sending ─────────────────────────────────────────────────────────────

async def test_the_next_seven_days_are_sent_once_and_nothing_else(db_session, fake):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    for ahead, minutes in ((-1, 30), (1, 40), (6, 50), (7, 60)):
        await _session(db_session, plan, day=TODAY + timedelta(days=ahead), minutes=minutes)
    assert await cw.run(db_session, NOW) == 3
    assert fake.names() == {"08": "Footing 1h10", "09": "Footing 40 min", "14": "Footing 50 min"}
    w = (await _records(db_session, user))[0]
    assert (w.provider, w.session_id, w.workout_id, w.day) == ("coros", row.id, 6, TODAY) and w.payload_hash
    before = len(fake.calls)
    assert await cw.run(db_session, NOW + timedelta(hours=2)) == 0 and len(fake.calls) == before
    assert await _held(db_session, row)


async def test_nothing_is_sent_when_it_should_not_be(db_session, fake):
    user, plan = await _athlete(db_session, on=False)
    row = await _session(db_session, plan)
    assert await cw.run(db_session, NOW) == 0  # the switch is off
    await cw.turn(db_session, user, True)
    await db_session.commit()
    assert await cw.run(db_session, NOW.replace(hour=4)) == 0 == await cw.run(db_session, NOW.replace(hour=22))
    row.status = co.DONE
    await db_session.commit()
    assert await cw.run(db_session, NOW) == 0
    row.status, row.kind = co.PLANNED, cp.RACE
    await db_session.commit()
    assert await cw.run(db_session, NOW) == 0 and fake.calls == []


async def test_the_session_of_a_day_marked_unavailable_is_sent_too(db_session, fake):
    """23 Dec 2026: the owner's own, run that evening, had never left."""
    _user, plan = await _athlete(db_session)
    plan.fixed = {"off": [TODAY.isoformat()]}
    await _session(db_session, plan)
    assert await cw.run(db_session, NOW) == 1 and len(fake.calendar) == 1


async def test_today_s_session_proposes_the_sending_only_while_it_is_off(db_session, fake, monkeypatch):
    user, plan = await _athlete(db_session, on=False)
    row, later = await _session(db_session, plan), await _session(db_session, plan, day=TODAY + timedelta(days=2))
    rows = [row, later, await _session(db_session, plan, status=co.DONE)]
    assert await cw.offered(db_session, user, rows, TODAY) == {row.id}

    async def garmin(_db, _user_id):
        return [N(provider="garmin")]

    with monkeypatch.context() as m:
        m.setattr(watch_targets, "links", garmin)
        assert await cw.offered(db_session, user, rows, TODAY) == set(), "already sent to a Garmin"
    await cw.turn(db_session, user, True)
    await db_session.commit()
    assert await cw.offered(db_session, user, rows, TODAY) == set(), "on: nothing said"
    await cw.turn(db_session, user, False)
    await coros.disconnect(db_session, await coros.connection_for(db_session, user.id))
    assert await cw.offered(db_session, user, rows, TODAY) == set()


async def test_a_session_of_that_name_already_there_is_not_made_again(db_session, fake):
    user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    fake.calendar[3] = {"courseName": "Footing 1h10"}
    assert await cw.run(db_session, NOW) == 0
    assert list(fake.calendar) == [3] and (await _records(db_session, user))[0].workout_id == 3


async def test_an_answer_lost_never_makes_a_second_one(db_session, fake):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    fake.lose = {"createScheduledWorkout"}
    assert await cw.run(db_session, NOW) == 0 and len(fake.calendar) == 1
    await db_session.refresh(user)
    await db_session.refresh(row)
    assert not await _held(db_session, row)
    fake.lose = set()
    n = len(fake.calls)
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 0 and len(fake.calls) == n  # not before RETRY
    await cw.run(db_session, NOW + cw.RETRY)
    assert len(fake.calendar) == 1 and (await _records(db_session, user))[0].workout_id == 6
    assert await _held(db_session, row)


async def test_a_session_changed_that_day_is_rewritten_in_place(db_session, fake):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    await cw.run(db_session, NOW)
    row.minutes, row.structure = 40, cp.default_structure(cp.FOOTING, 40)
    await db_session.commit()
    assert not await _held(db_session, row)
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 1
    assert {i: c["courseName"] for i, c in fake.calendar.items()} == {6: "Footing 40 min"}


async def test_the_next_day_adds_only_the_day_that_enters(db_session, fake):
    _user, plan = await _athlete(db_session)
    for ahead in range(8):
        await _session(db_session, plan, day=TODAY + timedelta(days=ahead), minutes=40 + ahead)
    assert await cw.run(db_session, NOW) == 7
    fake.calls.clear()
    assert await cw.run(db_session, NOW + timedelta(days=1)) == 1
    assert fake.tools() == ["queryTrainingSchedule", "createScheduledWorkout"] and len(fake.calendar) == 8


async def test_a_new_maximum_reaches_the_sessions_already_sent_the_next_day(db_session, fake, monkeypatch):
    _user, plan = await _athlete(db_session)
    await _session(db_session, plan, day=TODAY + timedelta(days=2))
    await cw.run(db_session, NOW)

    async def targets(db, user):
        return 180, None
    monkeypatch.setattr(watch_targets, "targets_of", targets)
    assert await cw.run(db_session, NOW + timedelta(days=1)) == 1
    assert fake.calendar[6]["sections"][0]["intensityValueEnd"] < 151


async def test_a_session_moved_gives_its_place_to_the_one_that_comes(db_session, fake):
    user, plan = await _athlete(db_session)
    first = await _session(db_session, plan)
    await cw.run(db_session, NOW)
    first.day = TODAY + timedelta(days=1)
    second = await _session(db_session, plan, minutes=45)
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 2
    assert fake.names() == {"08": "Footing 45 min", "09": "Footing 1h10"} and len(fake.calendar) == 2
    assert [w.session_id for w in await _records(db_session, user)] == [second.id, first.id]


async def test_two_sessions_swapped_are_rewritten_where_they_are(db_session, fake):
    _user, plan = await _athlete(db_session)
    a = await _session(db_session, plan, day=TODAY + timedelta(days=1))
    b = await _session(db_session, plan, day=TODAY + timedelta(days=3), minutes=45)
    await cw.run(db_session, NOW)
    a.day, b.day = b.day, a.day
    await db_session.commit()
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 2
    assert fake.names() == {"09": "Footing 45 min", "11": "Footing 1h10"} and len(fake.calendar) == 2


async def test_a_day_left_empty_says_rest_until_a_session_comes_back(db_session, fake):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan, day=TODAY + timedelta(days=1))
    await cw.run(db_session, NOW)
    row.day = TODAY + timedelta(days=2)
    await db_session.commit()
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 2
    assert fake.names() == {"09": "Repos", "10": "Footing 1h10"}
    n = len(fake.calls)
    assert await cw.run(db_session, NOW + timedelta(minutes=20)) == 0 and len(fake.calls) == n, "said once"
    row.day = TODAY + timedelta(days=1)
    await db_session.commit()
    assert await cw.run(db_session, NOW + timedelta(minutes=30)) == 2
    assert fake.names() == {"09": "Footing 1h10", "10": "Repos"} and len(fake.calendar) == 2
    assert len(await _records(db_session, user)) == 2


async def test_a_plan_stopped_leaves_no_session_ahead(db_session, fake):
    _user, plan = await _athlete(db_session)
    row = await _session(db_session, plan, day=TODAY + timedelta(days=1))
    await cw.run(db_session, NOW)
    w = await db_session.scalar(select(WatchWorkout))
    w.session_id = None  # the foreign key's SET NULL
    await db_session.delete(row)
    await db_session.delete(plan)
    await db_session.commit()
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 1 and fake.names() == {"09": "Repos"}


async def test_a_session_done_keeps_what_was_sent(db_session, fake):
    _user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    await cw.run(db_session, NOW)
    row.status = co.DONE
    await db_session.commit()
    n = len(fake.calls)
    assert await cw.run(db_session, NOW + timedelta(hours=2)) == 0 and len(fake.calls) == n


async def test_one_session_refused_leaves_the_others_to_the_next_round(db_session, fake):
    user, plan = await _athlete(db_session)
    for ahead in range(3):
        await _session(db_session, plan, day=TODAY + timedelta(days=ahead), minutes=40 + ahead)
    fake.fail = {"createScheduledWorkout"}
    assert await cw.run(db_session, NOW) == 0
    fake.fail = set()
    await db_session.refresh(user)
    await db_session.refresh(plan)
    for r in await co.sessions_of(db_session, plan):
        await db_session.refresh(r)
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 2
    assert await cw.run(db_session, NOW + cw.RETRY) == 1 and len(fake.calendar) == 3


@pytest.mark.parametrize("gone", [True, False])
async def test_a_workout_deleted_or_locked_at_coros_is_left_alone(db_session, fake, gone):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    await cw.run(db_session, NOW)
    fake.calendar.clear() if gone else fake.locked.add(6)
    row.minutes, row.structure = 40, cp.default_structure(cp.FOOTING, 40)
    await db_session.commit()
    kept = dict(fake.calendar)
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 0 and fake.calendar == kept
    n = len(fake.calls)
    await cw.run(db_session, NOW + timedelta(hours=3))
    assert len(fake.calls) == n and not await _held(db_session, row)


async def test_a_refused_token_is_refreshed_once(db_session, fake):
    _user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    fake.token = "at-2"
    assert await cw.run(db_session, NOW) == 1 and len(fake.calendar) == 1


async def test_a_failure_leaves_the_sync_s_state_alone(db_session, fake):
    user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    fake.fail = {"createScheduledWorkout"}
    assert await cw.run(db_session, NOW) == 0
    await db_session.refresh(user)
    conn = await coros.connection_for(db_session, user.id)
    await db_session.refresh(conn)
    assert conn.last_error is None and conn.needs_reauth is False
    fake.fail = set()
    assert await cw.run(db_session, NOW + cw.RETRY) == 1


# ── the switch, the pages ───────────────────────────────────────────────────

async def test_the_switch_in_reglages(client, db_session, fake, monkeypatch):
    user, plan = await _athlete(db_session, on=False)
    queued = []
    monkeypatch.setattr(cw, "queue", queued.append)
    client._transport.app.dependency_overrides[get_current_user] = lambda: user
    async with httpx.AsyncClient(transport=client._transport, base_url="https://test") as web:
        r = await web.post("/settings/coros/workouts", data={"value": "on"})
        assert r.status_code == 303 and r.headers["location"] == "/coaching?refaire=1&outil=montre#coros-seances"
        assert queued == [user.id] and (await cw.offer(db_session, user)) == {"on": True}
        await web.post("/settings/coros/workouts", data={"value": "on"})
        assert queued == [user.id]
        r = await web.post("/settings/coros/workouts", data={"value": "on", "jour": "2026-12-10"})
        assert r.headers["location"] == "/coaching?d=2026-12-10"
        r = await web.post("/settings/coros/workouts", data={"value": "off", "jour": "//evil.example"})
        assert r.headers["location"] == "/coaching?refaire=1&outil=montre#coros-seances"
        assert (await cw.offer(db_session, user)) == {"on": False}


async def test_disconnecting_forgets_what_was_sent(db_session, fake):
    user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    await cw.run(db_session, NOW)
    await coros.disconnect(db_session, await coros.connection_for(db_session, user.id))
    assert await _records(db_session, user) == [] and await cw.offer(db_session, user) is None
