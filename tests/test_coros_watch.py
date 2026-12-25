"""The coming sessions on the COROS watch (app/services/coros_watch): the mapping of each kind of session, the sending
against a fake COROS MCP server whose answers are the real ones (22 Dec 2026), never twice, the changes of the plan, the
failures, the switch and what the pages say."""
import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace as N

import httpx
import pytest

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
    """The MCP server: training plans, held to COROS's own rules, its answers the real ones (25 Dec 2026)."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.plans: dict[str, dict] = {}  # {id: name, start, weeks, days {dayNo: [names]}, editable}
        self.courses: dict[str, dict] = {}  # the last course written of each name
        self.next = 482706607334146474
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

    def names(self) -> dict[str, str]:
        """What the athlete sees: {MM-DD: the day's workouts}."""
        return {f"{d:%m-%d}": " + ".join(names) for p in self.plans.values() for n, names in sorted(p["days"].items())
                for d in [p["start"] + timedelta(days=n)]}

    def write(self, plan: dict, args: dict) -> None:
        days: dict[int, list[str]] = {}
        for c in args.get("courseList") or []:
            assert c["courseName"] and c["courseDescription"]
            assert bool(c["sections"]) == (c["sportType"] != 4), "a rest entry only is empty"
            days.setdefault(c["dayNo"], []).extend([] if c["sportType"] == 4 else [c["courseName"]])
            self.courses[c["courseName"]] = c
        weeks = args["planInfo"].get("totalWeeks", plan["weeks"])
        if weeks != plan["weeks"]:
            (phase,) = args["phaseInfo"]["periodization"]
            assert phase["startDate"] == int(f"{plan['start']:%Y%m%d}") and phase["durationWeeks"] == weeks
            assert date.fromisoformat(str(phase["endDate"])).weekday() == 6
        assert 4 <= weeks <= 16
        size = weeks * 7 - plan["start"].weekday()
        assert all(0 <= n < size for n in days), "a day outside the plan"
        merged = {n: names for n, names in {**plan["days"], **days}.items() if names and n < size}
        assert any(n >= size - 7 for n in merged), "the final week must contain at least one workout"
        plan.update(weeks=weeks, days=merged)

    def answer(self, name, args) -> tuple[str, bool]:
        if name == "queryTrainingPlanLibrary":
            return "Training Plan Library\n========================\nPlans on this page: 1\n\n" + "\n\n".join(
                f"{i}. {p['name']} [In progress] [mcp]\n   Plan ID: {k}\n   Record role: execution\n"
                f"   Editable via MCP: {'yes' if p['editable'] else 'no'}\n"
                f"   Dates: {p['start']} to {cw._end({'start': str(p['start']), 'weeks': p['weeks']})}\n"
                f"   Weeks: {p['weeks']}" for i, (k, p) in enumerate(self.plans.items(), 1)), False
        info = args["planInfo"]
        if name == "createTrainingPlan":
            plan = {"name": info["planName"], "start": date.fromisoformat(str(info["planStartDate"])), "weeks": 0,
                    "days": {}, "editable": True}
            self.write(plan, args)
            self.next += 1
            self.plans[str(self.next)] = plan
            return f"Training plan saved and running.\nPlan ID: {self.next}\nStart Day: {plan['start']}", False
        assert name == "updateTrainingPlan"
        if not self.plans.get(info["planId"], {}).get("editable"):
            return "Tool call anomalies detected. High risk of session context pollution.", False
        self.write(self.plans[info["planId"]], args)
        return "Training plan updated successfully.\nUpdated days (dayNo): 4", False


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


async def _state(db, user) -> dict:
    conn = await coros.connection_for(db, user.id)
    await db.refresh(conn)
    return conn.workouts_plan or {}


def _ahead(days: int):
    return TODAY + timedelta(days=days)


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


def test_the_plans_in_progress_are_read():
    text = ("Training Plan Library\n====\nPlans on this page: 2\n\n1. PaceForge [In progress] [mcp]\n   Plan ID: 48\n"
            "   Record role: execution\n   Editable via MCP: yes\n   Dates: 2026-12-26 to 2027-01-17\n   Weeks: 4\n\n"
            "2. Bloc 2 : base (déc) [In progress] [mcp]\n   Plan ID: 49\n   Record role: execution\n"
            "   Editable via MCP: no\n   Modification: unavailable.\n   Dates: 2026-12-28 to 2027-04-18\n")
    one, two = cw.listed(text)
    assert (one.id, one.name, one.ours, one.end.isoformat()) == ("48", "PaceForge", True, "2027-01-17")
    assert (two.id, two.name, two.ours) == ("49", "Bloc 2 : base (déc)", False) and cw.listed("none") == []


# ── the sending ─────────────────────────────────────────────────────────────

async def test_this_week_and_the_next_three_are_sent_once(db_session, fake):
    user, plan = await _athlete(db_session)  # a Tuesday
    for ahead, minutes in ((-1, 30), (0, 70), (1, 40), (26, 50), (27, 60)):
        await _session(db_session, plan, day=_ahead(ahead), minutes=minutes)
    assert await cw.run(db_session, NOW) == 3
    assert fake.names() == {"12-08": "Footing 1h10", "12-09": "Footing 40 min", "01-03": "Footing 50 min"}
    assert fake.tools() == ["queryTrainingPlanLibrary", "createTrainingPlan"]
    (one,) = (await _state(db_session, user))["plans"]
    assert (one["start"], one["weeks"], len(one["days"])) == ("2026-12-08", 4, 3)
    n = len(fake.calls)
    assert await cw.run(db_session, NOW + timedelta(hours=2)) == 0 and len(fake.calls) == n
    await cw.run(db_session, NOW + timedelta(days=6))  # the next Monday: a week more
    assert fake.names()["01-04"] == "Footing 1h00" and len(fake.plans) == 1
    assert (await _state(db_session, user))["plans"][0]["weeks"] == 5


async def test_a_session_moved_leaves_its_day(db_session, fake):
    _user, plan = await _athlete(db_session)
    row = await _session(db_session, plan, day=_ahead(1))
    await _session(db_session, plan, day=_ahead(25), minutes=45)
    await cw.run(db_session, NOW)
    row.day = _ahead(2)
    await db_session.commit()
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 2
    assert fake.names() == {"12-10": "Footing 1h10", "01-02": "Footing 45 min"}
    assert [c["dayNo"] for c in fake.calls[-1][1]["courseList"]] == [1, 2], "only the days that change"


async def test_a_session_changed_and_a_second_one_the_same_day(db_session, fake):
    _user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    await cw.run(db_session, NOW)
    row.minutes, row.structure = 40, cp.default_structure(cp.FOOTING, 40)
    await _session(db_session, plan, minutes=20)
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 1
    assert fake.names()["12-08"] == "Footing 40 min + Footing 20 min"


async def test_a_new_maximum_reaches_the_sessions_the_next_day(db_session, fake, monkeypatch):
    _user, plan = await _athlete(db_session)
    await _session(db_session, plan, day=_ahead(2))
    await _session(db_session, plan, day=_ahead(25))
    await cw.run(db_session, NOW)

    async def targets(db, user):
        return 180, None
    monkeypatch.setattr(watch_targets, "targets_of", targets)
    assert await cw.run(db_session, NOW + timedelta(days=1)) == 2
    assert fake.courses["Footing 1h10"]["sections"][0]["intensityValueEnd"] < 151


async def test_a_plan_stopped_leaves_only_its_end(db_session, fake):
    _user, plan = await _athlete(db_session)
    for ahead in (1, 3, 25):
        await _session(db_session, plan, day=_ahead(ahead))
    await cw.run(db_session, NOW)
    for r in await co.sessions_of(db_session, plan):
        await db_session.delete(r)
    await db_session.delete(plan)
    await db_session.commit()
    await cw.run(db_session, NOW + timedelta(minutes=10))
    assert fake.names() == {"01-03": "Fin du plan PaceForge"}
    n = len(fake.calls)
    await cw.run(db_session, NOW + timedelta(minutes=20))
    assert len(fake.calls) == n
    await cw.run(db_session, NOW + timedelta(days=40))
    assert len(fake.plans) == 1, "over: none made without a session"


async def test_a_day_done_or_behind_is_never_written(db_session, fake):
    _user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    later = await _session(db_session, plan, day=_ahead(25))
    await cw.run(db_session, NOW)
    row.status = co.DONE
    later.minutes = 50
    later.structure = cp.default_structure(cp.FOOTING, 50)
    await db_session.commit()
    assert await cw.run(db_session, NOW + timedelta(hours=2)) == 1
    assert [c["dayNo"] for c in fake.calls[-1][1]["courseList"]] == [25] and fake.names()["12-08"] == "Footing 1h10"


async def test_after_sixteen_weeks_another_plan_follows(db_session, fake):
    user, plan = await _athlete(db_session)
    for ahead in range(0, 180, 3):
        await _session(db_session, plan, day=_ahead(ahead))
    for day in range(0, 130):
        await cw.run(db_session, NOW + timedelta(days=day))
    first, second = fake.plans.values()
    assert first["weeks"] == 16 and second["start"] == cw._end({"start": str(first["start"]), "weeks": 16}) + timedelta(days=1)
    assert [p["start"] for p in (await _state(db_session, user))["plans"]] == [second["start"].isoformat()]
    whole = [d for p in fake.plans.values() for n in p["days"] for d in [p["start"] + timedelta(days=n)]]
    assert len(whole) == len(set(whole)) and whole == [_ahead(x) for x in range(0, 180, 3)][:len(whole)]


async def test_a_plan_quit_or_rearranged_in_the_coros_app_turns_the_sending_off(db_session, fake):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    await cw.run(db_session, NOW)
    next(iter(fake.plans.values()))["editable"] = False
    row.minutes, row.structure = 40, cp.default_structure(cp.FOOTING, 40)
    await db_session.commit()
    await cw.run(db_session, NOW + timedelta(minutes=10))
    await db_session.refresh(user)
    await db_session.refresh(plan)
    await db_session.refresh(row)
    assert (await cw.offer(db_session, user))["on"] is True, "refused once: looked at before it is believed"
    await cw.run(db_session, NOW + timedelta(minutes=10) + cw.RETRY)
    assert await cw.offer(db_session, user) == {"on": False, "other": False, "stopped": True}
    assert len(fake.plans) == 1
    fake.plans.clear()
    await cw.turn(db_session, user, True)
    await db_session.commit()
    assert await cw.run(db_session, NOW + timedelta(hours=3)) == 2 and len(fake.plans) == 1


async def test_another_plan_in_progress_is_said_until_it_is_stopped(db_session, fake):
    user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    fake.plans["1"] = {"name": "Bloc 2", "start": _ahead(3), "weeks": 15, "days": {}, "editable": False}
    await cw.run(db_session, NOW)
    assert (await cw.offer(db_session, user))["other"] is True
    del fake.plans["1"]
    await cw.run(db_session, NOW + cw.LOOK_AGAIN)
    assert await cw.offer(db_session, user) == {"on": True, "other": False, "stopped": False}


async def test_a_session_sent_alone_today_is_not_doubled(db_session, fake):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    await _session(db_session, plan, day=_ahead(1), minutes=40)
    db_session.add(WatchWorkout(user_id=user.id, provider="coros", session_id=row.id, day=TODAY, workout_id=8,
                                payload_hash="x", source_hash="x"))
    await db_session.commit()
    await cw.run(db_session, NOW)
    assert set(fake.names()) == {"12-09", "01-03"}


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
    assert await cw.run(db_session, NOW) == 0 and "createTrainingPlan" not in fake.tools()


async def test_the_session_of_a_day_marked_unavailable_is_sent_too(db_session, fake):
    """23 Dec 2026: the owner's own, run that evening, had never left."""
    _user, plan = await _athlete(db_session)
    plan.fixed = {"off": [TODAY.isoformat()]}
    await _session(db_session, plan)
    assert await cw.run(db_session, NOW) == 2 and len(fake.plans) == 1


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


async def test_an_answer_lost_never_makes_a_second_plan(db_session, fake):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    fake.lose = {"createTrainingPlan"}
    assert await cw.run(db_session, NOW) == 0 and len(fake.plans) == 1
    fake.lose, n = set(), len(fake.calls)
    for x in (user, plan, row):
        await db_session.refresh(x)
    assert await cw.run(db_session, NOW + timedelta(minutes=10)) == 0 and len(fake.calls) == n  # not before RETRY
    await cw.run(db_session, NOW + cw.RETRY)
    assert len(fake.plans) == 1 and fake.names() == {"12-08": "Footing 1h10", "01-03": "Fin du plan PaceForge"}
    assert (await _state(db_session, user))["plans"][0]["id"] in fake.plans


async def test_one_worker_at_a_time(db_session, fake):
    user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    conn = await coros.connection_for(db_session, user.id)
    assert await cw.claim(db_session, conn.id, NOW) and not await cw.claim(db_session, conn.id, NOW)
    assert await cw.run(db_session, NOW) == 0 and fake.calls == []
    await cw.release(db_session, conn.id)
    assert await cw.run(db_session, NOW) == 2


async def test_a_refused_token_is_refreshed_once(db_session, fake):
    _user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    fake.token = "at-2"
    assert await cw.run(db_session, NOW) == 2 and len(fake.plans) == 1


async def test_a_failure_leaves_the_sync_s_state_alone(db_session, fake):
    user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    fake.fail = {"createTrainingPlan"}
    assert await cw.run(db_session, NOW) == 0
    await db_session.refresh(user)
    conn = await coros.connection_for(db_session, user.id)
    await db_session.refresh(conn)
    assert conn.last_error is None and conn.needs_reauth is False
    fake.fail = set()
    await db_session.refresh(plan)
    for x in await co.sessions_of(db_session, plan):
        await db_session.refresh(x)
    assert await cw.run(db_session, NOW + cw.RETRY) == 2


# ── the switch, the pages ───────────────────────────────────────────────────

async def test_the_switch_in_reglages(client, db_session, fake, monkeypatch):
    user, plan = await _athlete(db_session, on=False)
    queued = []
    monkeypatch.setattr(cw, "queue", queued.append)
    client._transport.app.dependency_overrides[get_current_user] = lambda: user
    async with httpx.AsyncClient(transport=client._transport, base_url="https://test") as web:
        r = await web.post("/settings/coros/workouts", data={"value": "on"})
        assert r.status_code == 303 and r.headers["location"] == "/coaching?refaire=1&outil=montre#coros-seances"
        assert queued == [user.id] and (await cw.offer(db_session, user))["on"] is True
        await web.post("/settings/coros/workouts", data={"value": "on"})
        assert queued == [user.id]
        r = await web.post("/settings/coros/workouts", data={"value": "on", "jour": "2026-12-10"})
        assert r.headers["location"] == "/coaching?d=2026-12-10"
        r = await web.post("/settings/coros/workouts", data={"value": "off", "jour": "//evil.example"})
        assert r.headers["location"] == "/coaching?refaire=1&outil=montre#coros-seances"
        assert (await cw.offer(db_session, user))["on"] is False


async def test_disconnecting_forgets_what_was_sent(db_session, fake):
    user, plan = await _athlete(db_session)
    await _session(db_session, plan)
    await cw.run(db_session, NOW)
    await coros.disconnect(db_session, await coros.connection_for(db_session, user.id))
    assert await cw.offer(db_session, user) is None


async def test_the_switch_says_what_the_athlete_must_do(client, db_session):
    user, plan = await _athlete(db_session)
    client._transport.app.dependency_overrides[get_current_user] = lambda: user
    conn = await coros.connection_for(db_session, user.id)
    for on, state, said in ((NOW, None, "Synchronise ta montre"), (NOW, {"other": True}, "Un autre plan est en cours"),
                            (None, {"stopped": True}, "Arrêté : le plan")):
        conn.workouts_on_at, conn.workouts_plan = on, state
        await db_session.commit()
        assert said in (await client.get("/coaching?refaire=1&outil=montre")).text


async def test_the_third_failed_try_in_a_row_is_told_to_the_owner(db_session, fake, caplog):
    user, plan = await _athlete(db_session)
    row = await _session(db_session, plan)
    for i in range(4):
        fake.lose = {"createTrainingPlan"}
        fake.plans.clear()
        await cw.run(db_session, NOW + i * cw.RETRY)
        for x in (user, plan, row):
            await db_session.refresh(x)
    said = [r.levelname for r in caplog.records if "not sent (try" in r.getMessage()]
    assert said == ["WARNING", "WARNING", "ERROR", "WARNING"]
