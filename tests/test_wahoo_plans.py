"""The plan's sessions on Wahoo (app/connectors/wahoo_plans, a target of services/watch_targets): off, nothing changes;
on, the scopes asked, the plan.json of a session, what is sent, moved, rewritten and deleted, a session done never
touched, a planned workout never read back as an activity. Wahoo is a fake that answers as its documentation says
(read 23 Dec 2026)."""
import base64
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select

from app.celery_app import celery_app  # noqa: F401 (its schedule read before a test turns Wahoo on)
from app.config import settings
from app.connectors import base, wahoo_cloud, wahoo_plans
from app.crypto import encrypt_secret
from app.models import CoachingPlan, CoachingSession, OfficialConnection, User, WatchWorkout
from app.services import coaching_plan as cp
from app.services import health_consent
from app.services import watch_targets as wt
from tests.test_watch_targets import NOW, TODAY, _row, _session, web  # noqa: F401 (fixture)

READS = wahoo_cloud.SCOPES
ALL = f"{READS} {wahoo_plans.SCOPES}"


class FakeWahoo:
    def __init__(self):
        self.plans: dict[int, dict] = {}
        self.workouts: dict[int, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.next_id = 100
        self.status = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        assert request.headers["authorization"] == "Bearer at-1"
        if self.status:
            return httpx.Response(self.status, json={"error": "x"})
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        _, _, kind, *rest = path.split("/")
        held = self.plans if kind == "plans" else self.workouts
        prefix = "plan" if kind == "plans" else "workout"
        said = {k[len(prefix) + 1:-1]: v for k, v in form.items()}
        if "file" in said:
            head, data = said.pop("file").split(",", 1)
            assert head == "data:application/json;base64"
            said["json"] = json.loads(base64.b64decode(data))
        if not rest:
            if request.method == "GET":
                rows = [{"id": i, **x} for i, x in held.items()]
                if kind == "plans":
                    return httpx.Response(200, json=[p for p in rows
                                                     if p["external_id"] == request.url.params["external_id"]])
                return httpx.Response(200, json={"workouts": rows})
            self.next_id += 1
            held[self.next_id] = said
            return httpx.Response(201, json={"id": self.next_id, **said})
        i = int(rest[0])
        if i not in held:
            return httpx.Response(404)
        if request.method == "DELETE":
            del held[i]
            return httpx.Response(204)
        if request.method == "PUT":
            held[i].update(said)
        return httpx.Response(200, json={"id": i, **held[i]})

    def days(self) -> list[str]:
        return sorted(w["starts"][:10] for w in self.workouts.values())


@pytest.fixture
def wahoo(monkeypatch) -> FakeWahoo:
    fake = FakeWahoo()
    for key, value in (("WAHOO_CLOUD_ENABLED", True), ("WAHOO_CLOUD_CLIENT_ID", "c"), ("WAHOO_CLOUD_CLIENT_SECRET", "s"),
                       ("WAHOO_PLANS_ENABLED", True)):
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(fake.handler))
    monkeypatch.setattr(wt, "_today", lambda: NOW.date())
    monkeypatch.setattr(wt, "queue", lambda *_a, **_k: None)

    async def targets(db, user):
        return 190.0, None
    monkeypatch.setattr(wt, "targets_of", targets)
    return fake


async def _athlete(db, scopes: str = ALL, consent: bool = True) -> tuple[User, CoachingPlan]:
    user = User(email="stella@x.fr", email_verified=True, firstname="Stella", timezone="UTC")
    db.add(user)
    await db.flush()
    if consent:
        health_consent.record(user)
    plan = CoachingPlan(user_id=user.id, days="1,3,5,6", long_day=6, base_minutes=240,
                        start_monday=cp.monday_of(TODAY), generated_at=NOW)
    db.add_all([plan, OfficialConnection(user_id=user.id, provider="wahoo", provider_user_id="60462",
                                         access_token_encrypted=encrypt_secret("at-1"), scopes=scopes,
                                         expires_at=NOW + timedelta(days=3650), status="active")])
    await db.commit()
    return user, plan


async def _run(db, user) -> str:
    return await wt.run_target(db, user.id, "wahoo", NOW)


async def _records(db) -> list[WatchWorkout]:
    return list((await db.scalars(select(WatchWorkout).execution_options(populate_existing=True))).all())


def test_the_writing_scopes_are_asked_only_once_on(monkeypatch):
    def asked() -> str:
        return parse_qs(urlsplit(wahoo_cloud.authorize_url("s")).query)["scope"][0]

    assert not settings.WAHOO_PLANS_ENABLED and asked() == READS and not wt.enabled("wahoo")
    monkeypatch.setattr(settings, "WAHOO_PLANS_ENABLED", True)
    assert asked() == ALL and not wt.enabled("wahoo"), "Wahoo itself is off"
    assert wahoo_plans.granted(ALL) and not wahoo_plans.granted(READS) and not wahoo_plans.granted(None)


def test_a_threshold_session_is_written_step_by_step():
    kind, minutes, seuil = cp.quality_session("seuil", 3)
    p = wahoo_plans.workout(_row(kind, minutes, seuil), reference=190)
    steps = p["plan"]["intervals"]
    assert [s["name"] for s in steps] == ["Échauffement", "Effort 1/3", "Récup", "Effort 2/3", "Récup", "Effort 3/3",
                                          "Retour au calme"]
    assert [s["intensity_type"] for s in steps][:3] == ["wu", "active", "recover"] and steps[-1]["intensity_type"] == "cd"
    assert sum(s["exit_trigger_value"] for s in steps) == minutes * 60
    aim = steps[1]["targets"][0]
    assert aim["type"] == "hr" and 0 < aim["low"] <= aim["high"] and "targets" not in steps[2]
    assert {t["type"] for s in steps for t in s.get("targets", [])} == {"hr"}, "no pace"
    assert p["plan"]["header"]["workout_type_family"] == 1 and p["workout_type_id"] == 1 and p["minutes"] == minutes
    ride = wahoo_plans.workout(_row(cp.FOOTING, 60, cp.with_sport(cp.steady(60, 2), cp.BIKE)))
    assert ride["plan"]["header"]["workout_type_family"] == 0 and ride["workout_type_id"] == 0
    assert not wahoo_plans.sends(_row(cp.RACE, 60))


async def test_the_next_seven_days_are_sent_and_kept_in_step(db_session, wahoo):
    user, plan = await _athlete(db_session)
    first = _session(plan, TODAY + timedelta(days=1), cp.FOOTING, 60, cp.steady(60, 2))
    second = _session(plan, TODAY + timedelta(days=6), cp.FOOTING, 50, cp.steady(50, 2))
    db_session.add_all([first, second, _session(plan, TODAY + timedelta(days=7), cp.FOOTING, 40, cp.steady(40, 2))])
    await db_session.commit()
    assert await _run(db_session, user) == "done"
    assert wahoo.days() == [(TODAY + timedelta(days=n)).isoformat() for n in (1, 6)] and len(wahoo.plans) == 2
    w = next(x for x in wahoo.workouts.values() if x["workout_token"] == f"paceforge-{first.id}")
    assert int(w["plan_id"]) in wahoo.plans and w["minutes"] == "60"
    assert w["day_code"] == str((first.day - wahoo_plans.DAY_ZERO).days)
    assert await _run(db_session, user) == "idle"

    first.day, second.minutes, second.structure = TODAY + timedelta(days=2), 45, cp.steady(45, 2)
    await db_session.commit()
    assert await _run(db_session, user) == "done" and len(wahoo.workouts) == len(wahoo.plans) == 2
    assert wahoo.days() == [(TODAY + timedelta(days=n)).isoformat() for n in (2, 6)]
    assert {x["minutes"] for x in wahoo.workouts.values()} == {"60", "45"}, "the workout says the new duration too"

    await db_session.delete(second)
    await db_session.commit()
    assert await _run(db_session, user) == "done" and len(wahoo.workouts) == len(wahoo.plans) == 1


async def test_an_answer_lost_never_makes_a_second_one(db_session, wahoo):
    user, plan = await _athlete(db_session)
    db_session.add(_session(plan, TODAY, cp.FOOTING, 60, cp.steady(60, 2)))
    await db_session.commit()
    await _run(db_session, user)
    for w in await _records(db_session):
        await db_session.delete(w)
    await db_session.commit()
    assert await _run(db_session, user) == "done" and len(wahoo.workouts) == len(wahoo.plans) == 1


async def test_a_session_done_on_the_device_is_never_deleted(db_session, wahoo):
    user, plan = await _athlete(db_session)
    row = _session(plan, TODAY, cp.FOOTING, 60, cp.steady(60, 2))
    db_session.add(row)
    await db_session.commit()
    await _run(db_session, user)
    next(iter(wahoo.workouts.values()))["workout_summary"] = {"id": 1}
    await db_session.delete(row)
    await db_session.commit()
    assert await _run(db_session, user) == "done" and len(wahoo.workouts) == 1 and not await _records(db_session)


async def test_a_link_that_only_reads_sends_nothing_and_a_refusal_is_remembered(db_session, wahoo):
    user, plan = await _athlete(db_session, scopes=READS)
    db_session.add(_session(plan, TODAY, cp.FOOTING, 60, cp.steady(60, 2)))
    await db_session.commit()
    assert await _run(db_session, user) == "refused" and not wahoo.calls
    assert (await wt.block(db_session, user, "wahoo"))["allowed"] is False
    conn = await base.connection_for(db_session, user.id, "wahoo")
    conn.scopes, wahoo.status = ALL, 403
    await db_session.commit()
    assert await _run(db_session, user) == "refused"
    assert conn.scopes == READS and conn.workouts_on_at is None and conn.status == "active", "still read"


async def test_no_heart_rate_leaves_without_the_health_consent(db_session, wahoo):
    user, plan = await _athlete(db_session, consent=False)
    db_session.add(_session(plan, TODAY, cp.FOOTING, 60, cp.steady(60, 2)))
    await db_session.commit()
    assert await _run(db_session, user) == "done"
    sent = next(iter(wahoo.plans.values()))["json"]
    assert "targets" not in sent["intervals"][0] and "bpm" not in json.dumps(sent)


def test_a_planned_workout_is_not_an_activity():
    planned = {"id": 9, "starts": "2026-12-08T12:00:00.000Z", "minutes": 60, "workout_type_id": 1, "workout_token": "x"}
    assert wahoo_cloud.workout_fields(planned) is None
    assert wahoo_cloud.workout_fields({**planned, "workout_summary": {"id": 1, "duration_active_accum": "3500"}})


async def test_the_pages_say_it_only_once_on(web, db_session, wahoo, monkeypatch):  # noqa: F811
    user, _plan = await _athlete(db_session, scopes=READS)
    client = web.as_(user)
    assert 'href="/connect/wahoo?next=workouts"' in (await client.get("/settings")).text
    assert "PaceForge envoie aussi à ton compte Wahoo" in (await client.get("/privacy")).text
    monkeypatch.setattr(settings, "WAHOO_PLANS_ENABLED", False)
    assert "wahoo-workouts" not in (await client.get("/settings")).text
    page = (await client.get("/privacy")).text
    assert "sur la page de Wahoo, en lecture seule" in page and "à ton compte Wahoo les séances" not in page


async def test_a_new_name_reaches_the_day_even_when_the_run_stopped_in_between(db_session, wahoo):
    user, plan = await _athlete(db_session)
    row = CoachingSession(plan_id=plan.id, user_id=user.id, day=TODAY, kind=cp.FOOTING, minutes=30, status="planned",
                          structure=cp.default_structure(cp.FOOTING, 30))
    db_session.add(row)
    await db_session.commit()
    assert await _run(db_session, user) == "done"
    row.minutes, row.structure = 45, cp.default_structure(cp.FOOTING, 45)
    await db_session.commit()

    def stopped(request):
        if request.method == "PUT" and "/v1/workouts/" in str(request.url):
            return httpx.Response(503)
        return wahoo.handler(request)
    base._transport = httpx.MockTransport(stopped)
    assert await _run(db_session, user) == "later"
    base._transport = httpx.MockTransport(wahoo.handler)
    assert await _run(db_session, user) == "done"
    assert [w["minutes"] for w in wahoo.workouts.values()] == ["45"]
