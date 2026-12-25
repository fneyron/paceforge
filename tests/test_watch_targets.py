"""The plan's sessions on the Garmin watch (app/services/watch_targets, app/connectors/garmin_training): the mapping of
every kind of session (repeats, no target, heart rate, pace off and on), the sending against a fake Garmin (create,
update, move, cancel, delete, the hash that skips a call), the permission (missing, granted later, withdrawn: 412),
Garmin's errors (401, 429, 5xx, 404), the link removed, the plan redone and stopped, an AI adjustment applied then
undone, the follower, the feature off, the account deleted, the export, the migration.

The fake answers as the Training API's definitions and the public integrations describe it (docs/official-connectors.md
› « Les séances du plan sur la montre »): synthetic values only."""
import importlib.util
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as N

import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy import select

from app.config import settings
from app.connectors import base, garmin_connect
from app.connectors import garmin_training as gt
from app.crypto import encrypt_secret
from app.dependencies import get_current_user
from app.models import CoachingPlan, CoachingSession, OfficialConnection, User, WatchWorkout
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import watch_targets as wt

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)
TODAY = NOW.date()  # a Tuesday
API = "https://apis.garmin.com/training-api"
WELLNESS = "https://apis.garmin.com/wellness-api/rest"
TOKEN = "https://diauth.garmin.com/di-oauth2-service/oauth/token"
ALL = ["ACTIVITY_EXPORT", "HEALTH_EXPORT", "WORKOUT_IMPORT"]


# ── a fake Garmin: the Training API, the permissions, the token, the registration ──

class FakeGarmin:
    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []
        self.workouts: dict[int, dict] = {}
        self.schedules: dict[int, dict] = {}
        self.next_id = 1000
        self.permissions = list(ALL)
        self.fail: list[int] = []  # statuses answered to the next Training API calls, in order
        self.expired_tokens: set[str] = set()
        self.deregistered = 0
        self.n = 1
        self.user_id = "g-1"

    def _id(self) -> int:
        self.next_id += 1
        return self.next_id

    def training(self) -> list[tuple[str, str]]:
        return [(m, p) for m, p, _ in self.calls if p.startswith("/training-api")]

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?")[0]
        body = json.loads(request.content) if request.content and url != TOKEN else None
        bearer = request.headers.get("authorization", "")[7:]
        path = url.replace("https://apis.garmin.com", "")
        self.calls.append((request.method, path, body))
        if url == TOKEN:
            self.n += 1
            return httpx.Response(200, json={"access_token": f"at-{self.n}", "refresh_token": f"rt-{self.n}",
                                             "expires_in": 86400})
        if url == f"{WELLNESS}/user/id":
            return httpx.Response(200, json={"userId": self.user_id})
        if url == f"{WELLNESS}/user/permissions":
            return httpx.Response(200, json={"permissions": self.permissions})
        if url == f"{WELLNESS}/user/registration":
            self.deregistered += 1
            return httpx.Response(204)
        if not url.startswith(API):
            return httpx.Response(404)
        if bearer in self.expired_tokens:
            return httpx.Response(401)
        if self.fail:
            return httpx.Response(self.fail.pop(0), json={"message": "x"})
        if "WORKOUT_IMPORT" not in self.permissions:
            return httpx.Response(412, json={"message": "Invalid Permissions", "error": "PermissionsException"})
        parts = url[len(API):].strip("/").split("/")
        kind, ident = parts[0], (int(parts[1]) if len(parts) > 1 else None)
        store = self.workouts if kind == "workout" else self.schedules
        if request.method == "POST" and kind == "workout":
            wid = self._id()
            self.workouts[wid] = {**body, "workoutId": wid}
            return httpx.Response(200, json=self.workouts[wid])
        if request.method == "POST" and kind == "schedule":
            assert body["workoutId"] in self.workouts
            sid = self._id()
            self.schedules[sid] = {**body, "scheduleId": sid}
            return httpx.Response(200, json=sid)  # a bare integer
        if ident not in store:
            return httpx.Response(404)
        if request.method == "PUT":
            if kind == "workout":
                assert body["workoutId"] == ident, "an update carries the id of its path"
            store[ident] = body
            return httpx.Response(204)
        if request.method == "DELETE":
            del store[ident]
            return httpx.Response(204)
        return httpx.Response(405)

    def calendar(self) -> dict[str, str]:
        """{date: workout name} as the athlete's Garmin Connect calendar shows it."""
        return {s["date"]: self.workouts[s["workoutId"]]["workoutName"] for s in self.schedules.values()}


@pytest.fixture
def garmin(monkeypatch) -> FakeGarmin:
    fake = FakeGarmin()
    monkeypatch.setattr(settings, "GARMIN_CONNECT_ENABLED", True)
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_ID", "garmin-client")
    monkeypatch.setattr(settings, "GARMIN_CONNECT_CLIENT_SECRET", "garmin-secret")
    monkeypatch.setattr(settings, "GARMIN_TRAINING_ENABLED", True)
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(fake.handler))
    monkeypatch.setattr(gt, "SPACING_S", 0)
    # the day a removed link's coming sessions are counted from: the fixtures' own (else these tests age with the
    # calendar — seen on 15 Dec 2026, a week after the fixtures' week: nothing was « still to come »)
    monkeypatch.setattr(wt, "_today", lambda: NOW.date())
    fake.queued = []

    def queue(user_id, countdown=wt.DELAY_S, attempt=1):
        fake.queued.append(user_id)
    monkeypatch.setattr(wt, "queue", queue)

    async def targets(db, user):
        return user.max_heart_rate, None
    monkeypatch.setattr(wt, "targets_of", targets)
    return fake


@pytest.fixture
async def web(client):
    """The app over https (its session cookie is Secure: the flashes need it); `web.as_(user)` signs in."""
    async with httpx.AsyncClient(transport=client._transport, base_url="https://test") as c:
        def as_(user):
            client._transport.app.dependency_overrides[get_current_user] = lambda: user
            return c
        c.as_ = as_
        yield c


async def _athlete(db, *, scopes=" ".join(ALL), on=True, email="stella@x.fr") -> tuple[User, CoachingPlan]:
    user = User(email=email, email_verified=True, firstname="Stella", timezone="UTC", max_heart_rate=190)
    db.add(user)
    await db.flush()
    plan = CoachingPlan(user_id=user.id, days="1,3,5,6", long_day=6, base_minutes=120,
                        start_monday=cp.monday_of(TODAY), generated_at=NOW)
    db.add(plan)
    db.add(OfficialConnection(user_id=user.id, provider="garmin", provider_user_id=f"g-{user.id}",
                              access_token_encrypted=encrypt_secret("at-1"), refresh_token_encrypted=encrypt_secret("rt-1"),
                              expires_at=NOW + timedelta(days=400), scopes=scopes, status="active",
                              workouts_on_at=NOW if on else None))
    await db.commit()
    return user, plan


def _session(plan, day: date, kind=cp.FOOTING, minutes=30, structure=None, status=co.PLANNED) -> CoachingSession:
    return CoachingSession(plan_id=plan.id, user_id=plan.user_id, day=day, auto_day=day, kind=kind, minutes=minutes,
                           structure=structure if structure is not None else cp.default_structure(kind, minutes),
                           status=status, origin="auto", manual=False, pinned=False, seq=0, updated_at=NOW)


async def _week(db, plan) -> dict[str, CoachingSession]:
    """Stella's coming days: a footing tomorrow, a fartlek on Friday, a long run on Sunday; one session past the
    window, one done this morning, one missed yesterday."""
    _k, minutes, fartlek = cp.quality_session("fartlek", 5)
    rows = {"footing": _session(plan, TODAY + timedelta(days=1)),
            "fartlek": _session(plan, TODAY + timedelta(days=3), cp.QUALITY, minutes, fartlek),
            "long": _session(plan, TODAY + timedelta(days=5), cp.LONG, 40),
            "far": _session(plan, TODAY + timedelta(days=wt.WINDOW_DAYS), cp.FOOTING, 35),
            "done": _session(plan, TODAY, status=co.DONE),
            "missed": _session(plan, TODAY - timedelta(days=1), status=co.MISSED)}
    db.add_all(rows.values())
    await db.commit()
    return rows


async def _records(db, user) -> list[WatchWorkout]:
    return list((await db.execute(select(WatchWorkout).where(WatchWorkout.user_id == user.id)
                                  .order_by(WatchWorkout.day).execution_options(populate_existing=True))).scalars())


async def _run(db, user) -> dict:
    return await wt.run(db, user.id, now=NOW)


# ── the mapping ─────────────────────────────────────────────────────────────

def _row(kind, minutes, structure=None, day=TODAY):
    return N(id=1, kind=kind, minutes=minutes, structure=structure or cp.default_structure(kind, minutes), day=day,
             status=co.PLANNED)


def test_an_easy_run_without_a_maximum_is_open_and_says_the_feel():
    w = gt.workout(_row(cp.FOOTING, 30), reference=None)
    assert w["workoutName"] == "Footing 30 min" and w["sport"] == "RUNNING" and w["workoutProvider"] == "PaceForge"
    assert w["description"] == "Facile : tu peux tenir une conversation." and w["estimatedDurationInSecs"] == 1800
    (step,) = w["steps"]
    assert step == {"type": "WorkoutStep", "stepOrder": 1, "intensity": "ACTIVE",
                    "description": "Facile : tu peux tenir une conversation.", "durationType": "TIME",
                    "durationValue": 1800.0, "targetType": "OPEN"}
    assert "workoutId" not in w and "ownerId" not in w and len(w["workoutSourceId"]) <= 20


def test_an_easy_run_with_a_maximum_carries_its_heart_rate_range_in_bpm():
    (step,) = gt.workout(_row(cp.FOOTING, 45), reference=190)["steps"]
    assert step["targetType"] == "HEART_RATE" and (step["targetValueLow"], step["targetValueHigh"]) == (114.0, 151.0)
    assert step["description"] == "Cardio 114-151 bpm."
    assert gt.workout(_row(cp.LONG, 70), reference=190)["workoutName"] == "Sortie longue 1h10"


def test_an_interval_session_is_a_repeat_block_with_its_recoveries_and_no_rest_after_the_last():
    _k, minutes, structure = cp.quality_session("fartlek", 5)
    w = gt.workout(_row(cp.QUALITY, minutes, structure), reference=190)
    assert w["workoutName"] == "Fartlek 5 × 2 min"
    warm, repeat, cool = w["steps"]
    assert (warm["intensity"], warm["durationValue"], cool["intensity"]) == ("WARMUP", 900.0, "COOLDOWN")
    assert repeat["type"] == "WorkoutRepeatStep" and repeat["repeatType"] == "REPEAT_UNTIL_STEPS_CMPLT"
    assert repeat["repeatValue"] == 5 and repeat["skipLastRestStep"] is True
    effort, recovery = repeat["steps"]
    assert [s["stepOrder"] for s in (warm, repeat, effort, recovery, cool)] == [1, 2, 3, 4, 5]
    assert (effort["intensity"], effort["durationValue"], effort["targetType"]) == ("INTERVAL", 120.0, "OPEN")
    assert "trop court" in effort["description"], "a 2-min effort: the feel, the heart rate lags"
    assert (recovery["intensity"], recovery["durationValue"], recovery["description"]) == ("RECOVERY", 120.0, "Trot.")
    assert warm["durationValue"] + 5 * 120 + 4 * 120 + cool["durationValue"] == minutes * 60


def test_threshold_efforts_carry_their_zone_vite_efforts_say_theirs_in_words():
    _k, minutes, seuil = cp.quality_session("seuil", 3)
    effort = gt.workout(_row(cp.QUALITY, minutes, seuil), reference=190)["steps"][1]["steps"][0]
    assert effort["targetType"] == "HEART_RATE" and effort["targetValueLow"] < effort["targetValueHigh"]
    _k, minutes, inter = cp.quality_session("intervalles", 4)
    effort = gt.workout(_row(cp.QUALITY, minutes, inter), reference=190)["steps"][1]["steps"][0]
    assert effort["targetType"] == "OPEN" and "Cardio en fin d'effort : 171-181 bpm." in effort["description"]


def test_hills_never_carry_a_pace_the_fixed_session_and_the_race_are_open():
    critical = N(cs=4.0, d_prime=200.0, points=(), runs=10)
    _k, minutes, hills = cp.quality_session("cotes_longues", 4)
    w = gt.workout(_row(cp.HILLS, minutes, hills), reference=190, critical=critical, pace_on=True)
    effort, recovery = w["steps"][1]["steps"]
    assert w["workoutName"] == "Côtes longues 4 × 4 min" and effort["targetType"] == "OPEN"
    assert effort["description"].startswith("En côte, à l'effort.") and recovery["description"] == "Récup en descente."
    assert "/km" not in json.dumps(w["steps"][1])
    fixed = cp.fixed_structure(cp.Fixed(1, 75, "Club du mardi"))
    w = gt.workout(_row(cp.QUALITY, 75, fixed), reference=190)
    assert w["workoutName"] == "Club du mardi 1h15" and w["description"] == "Son contenu est le tien."
    assert w["steps"] == [{"type": "WorkoutStep", "stepOrder": 1, "intensity": "ACTIVE",
                           "description": "Son contenu est le tien.", "durationType": "TIME", "durationValue": 4500.0,
                           "targetType": "OPEN"}]
    goal = cp.Goal(race_day=TODAY, race_minutes=95, name="Trail des Crêtes")
    race = _row(cp.RACE, 95, {**cp.steady(95, 3, "course"), "text": "Trail des Crêtes"})
    w = gt.workout(race, reference=190, goal=goal)
    assert w["workoutName"] == "Trail des Crêtes" and w["estimatedDurationInSecs"] == 5700
    assert w["steps"] == [{"type": "WorkoutStep", "stepOrder": 1, "intensity": "ACTIVE",
                           "description": "Trail des Crêtes", "durationType": "OPEN", "targetType": "OPEN"}]


def test_paces_stay_in_the_words_until_the_setting_and_then_go_as_metres_per_second_slow_low():
    critical = N(cs=4.0, d_prime=200.0, points=(), runs=10)
    _k, minutes, seuil = cp.quality_session("seuil", 3)
    off = gt.workout(_row(cp.QUALITY, minutes, seuil), reference=None, critical=critical)["steps"][1]["steps"][0]
    assert off["targetType"] == "OPEN" and "/km sur le plat" in off["description"]
    on = gt.workout(_row(cp.QUALITY, minutes, seuil), reference=None, critical=critical,
                    pace_on=True)["steps"][1]["steps"][0]
    assert on["targetType"] == "PACE" and on["targetValueLow"] < on["targetValueHigh"] < 10, "m/s, the slow one low"
    from app.services import coaching_pace as pace
    fast, slow = pace.threshold(critical)
    assert (on["targetValueLow"], on["targetValueHigh"]) == (round(1000 / slow, 3), round(1000 / fast, 3))
    easy = gt.workout(_row(cp.FOOTING, 40), reference=None, critical=critical, pace_on=True)["steps"][0]
    assert easy["targetType"] == "OPEN" and easy["description"].startswith("Pas plus vite que"), "a max is no range"


def test_an_ai_target_replaces_the_bands_and_the_words_fit_a_watch():
    structure = {**cp.steady(40, 2), "cible": {"hr": [120, 140]}}
    (step,) = gt.workout(_row(cp.FOOTING, 40, structure), reference=190)["steps"]
    assert (step["targetValueLow"], step["targetValueHigh"]) == (120.0, 140.0)
    assert gt.plain("152 –⁠170 bpm l’effort", 100) == "152 -170 bpm l'effort"
    assert len(gt.plain("x" * 2000, gt.DESCRIPTION_MAX)) == gt.DESCRIPTION_MAX
    assert gt.digest({"a": 1, "b": [2]}) == gt.digest({"b": [2], "a": 1})


# ── the sending ─────────────────────────────────────────────────────────────

async def test_the_window_is_sent_once_then_nothing_is_called_while_nothing_changed(db_session, garmin):
    user, plan = await _athlete(db_session)
    rows = await _week(db_session, plan)
    assert await _run(db_session, user) == {"garmin": "done"}
    assert garmin.training() == [("POST", "/training-api/workout"), ("POST", "/training-api/schedule")] * 3
    assert garmin.calendar() == {(TODAY + timedelta(days=1)).isoformat(): "Footing 30 min",
                                 (TODAY + timedelta(days=3)).isoformat(): "Fartlek 5 × 2 min",
                                 (TODAY + timedelta(days=5)).isoformat(): "Sortie longue 40 min"}
    recs = await _records(db_session, user)
    assert [r.session_id for r in recs] == [rows[k].id for k in ("footing", "fartlek", "long")]
    assert all(r.schedule_id and len(r.payload_hash) == 64 for r in recs)
    garmin.calls.clear()
    assert await _run(db_session, user) == {"garmin": "idle"} and garmin.training() == []
    conn = await base.connection_for(db_session, user.id, "garmin")
    assert conn.workouts_claimed_at is None, "the claim is released"


async def test_a_change_updates_a_move_reschedules_a_cancel_deletes(db_session, garmin):
    user, plan = await _athlete(db_session)
    rows = await _week(db_session, plan)
    await _run(db_session, user)
    garmin.calls.clear()
    rows["footing"].minutes = 40  # a new duration: the workout only
    rows["footing"].structure = cp.default_structure(cp.FOOTING, 40)
    rows["fartlek"].day = TODAY + timedelta(days=4)  # moved: the schedule only
    rows["long"].status = co.CANCELLED  # removed: both deleted
    await db_session.commit()
    assert await _run(db_session, user) == {"garmin": "done"}
    assert sorted((m, p.split("/")[2]) for m, p in garmin.training()) == [
        ("DELETE", "schedule"), ("DELETE", "workout"), ("PUT", "schedule"), ("PUT", "workout")]
    assert garmin.calendar() == {(TODAY + timedelta(days=1)).isoformat(): "Footing 40 min",
                                 (TODAY + timedelta(days=4)).isoformat(): "Fartlek 5 × 2 min"}
    assert len(await _records(db_session, user)) == 2


def _wid(garmin, name):
    return next(wid for wid, w in garmin.workouts.items() if w["workoutName"] == name)


async def test_done_missed_unavailable_and_out_of_the_window(db_session, garmin):
    user, plan = await _athlete(db_session)
    rows = await _week(db_session, plan)
    today = _session(plan, TODAY, cp.FOOTING, 30)
    db_session.add(today)
    await db_session.commit()
    await _run(db_session, user)
    assert TODAY.isoformat() in garmin.calendar()
    garmin.calls.clear()
    today.status = co.DONE  # done this morning: left on the watch, forgotten here
    co.set_off(plan, TODAY + timedelta(days=1), True, TODAY)  # « pas disponible » tomorrow: deleted
    rows["long"].day = TODAY + timedelta(days=wt.WINDOW_DAYS + 2)  # beyond the window: deleted, sent again later
    await db_session.commit()
    await _run(db_session, user)
    assert TODAY.isoformat() in garmin.calendar(), "a session done stays on the watch"
    assert set(garmin.calendar()) == {TODAY.isoformat(), (TODAY + timedelta(days=3)).isoformat()}
    assert [r.session_id for r in await _records(db_session, user)] == [rows["fartlek"].id]
    assert all(m == "DELETE" for m, _ in garmin.training())


async def test_without_the_permission_nothing_is_sent_and_reglages_says_so(db_session, garmin, client):
    user, plan = await _athlete(db_session, scopes="ACTIVITY_EXPORT HEALTH_EXPORT", on=False)
    await _week(db_session, plan)
    assert await _run(db_session, user) == {"garmin": "refused"} and garmin.training() == []
    client._transport.app.dependency_overrides[get_current_user] = lambda: user
    page = (await client.get("/settings")).text
    assert "doit autoriser" not in page and 'href="/connect/garmin?next=workouts"' in page, "one button, no sentence"
    assert ">Envoyer mes séances sur ma montre</a>" in page and 'id="garmin-workouts-switch"' not in page
    assert "ne partage pas" not in page, "the write permission is never said missing"
    assert (await client.post("/connect/garmin/workouts", data={"value": "on"})).status_code in (404, 405), "no switch"
    conn = await base.connection_for(db_session, user.id, "garmin")
    await db_session.refresh(conn)
    assert conn.workouts_on_at is None and garmin.queued == []


async def test_no_switch_a_link_that_grants_the_sending_sends_by_itself(db_session, garmin, web):
    """Owner, 9 Dec 2026: « Pas besoin d'interrupteur pour envoyer les séances, fais-le automatiquement »."""
    user, plan = await _athlete(db_session, on=False)  # the permission granted, nothing started yet
    await _week(db_session, plan)
    client = web.as_(user)
    await _run(db_session, user)
    assert len(garmin.calendar()) == 3
    page = (await client.get("/settings")).text
    assert "garmin-workouts" not in page and "sur ma montre" not in page, "granted: nothing to show, nothing to do"
    conn = await base.connection_for(db_session, user.id, "garmin")
    await db_session.refresh(conn)
    assert conn.workouts_on_at is not None, "since when, remembered"
    # the rounds start a link made before the feature was on
    conn.workouts_on_at = None
    await db_session.commit()
    assert await wt.follow_all(db_session) == [user.id]
    # the permission withdrawn at Garmin: nothing more is tried
    conn.scopes = "ACTIVITY_EXPORT HEALTH_EXPORT"
    assert wt.follow(conn) is False and conn.workouts_on_at is None


async def test_authorising_again_updates_the_same_link_and_starts_the_sending(db_session, garmin, web):
    from urllib.parse import parse_qs, urlsplit

    user, plan = await _athlete(db_session, scopes="ACTIVITY_EXPORT HEALTH_EXPORT", on=False)
    await _week(db_session, plan)
    from app.services.health_consent import HEALTH_CONSENT_VERSION
    user.health_consent_at, user.health_consent_version = NOW, HEALTH_CONSENT_VERSION  # Garmin brings health data
    await db_session.commit()
    conn = await base.connection_for(db_session, user.id, "garmin")
    link_id, garmin.user_id = conn.id, conn.provider_user_id
    c = web.as_(user)
    r = await c.get("/connect/garmin?next=workouts")
    assert r.status_code == 302 and r.headers["location"].startswith("https://connect.garmin.com/oauth2Confirm")
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    r = await c.get(f"/connect/garmin/callback?code=c&state={state}")
    assert r.status_code == 303 and r.headers["location"] == "/settings#official-garmin"
    links = (await db_session.execute(select(OfficialConnection).where(OfficialConnection.user_id == user.id)
                                      .execution_options(populate_existing=True))).scalars().all()
    assert [x.id for x in links] == [link_id], "the same link, never a second one"
    assert garmin_connect.can_send(links[0].scopes) and links[0].workouts_on_at is not None
    assert garmin.queued == [user.id]
    page = (await c.get("/settings")).text
    assert "Tes prochaines séances arrivent sur ta montre Garmin." in page and "garmin-workouts" not in page


async def test_the_permission_granted_later_by_garmin_s_push_sends(db_session, garmin):
    user, plan = await _athlete(db_session, scopes="ACTIVITY_EXPORT HEALTH_EXPORT")
    await _week(db_session, plan)
    conn = await base.connection_for(db_session, user.id, "garmin")
    item = {"userId": conn.provider_user_id, "permissions": ALL}
    await garmin_connect.process(db_session, "userPermissionsChange", [{"conn": conn.id, "item": item}])
    assert garmin.queued == [user.id] and garmin_connect.can_send(conn.scopes)
    assert garmin_connect.missing_permissions(conn.scopes) == []
    await _run(db_session, user)
    assert len(garmin.calendar()) == 3


async def test_a_412_reads_the_permissions_again_and_sends_nothing_more(db_session, garmin):
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    garmin.permissions = ["ACTIVITY_EXPORT", "HEALTH_EXPORT"]  # withdrawn at Garmin, no push yet
    assert await _run(db_session, user) == {"garmin": "refused"}
    conn = await base.connection_for(db_session, user.id, "garmin")
    await db_session.refresh(conn)
    assert conn.scopes == "ACTIVITY_EXPORT HEALTH_EXPORT" and garmin.workouts == {}
    garmin.calls.clear()
    assert await _run(db_session, user) == {"garmin": "refused"} and garmin.training() == []


async def test_a_401_refreshes_the_token_once_and_goes_on(db_session, garmin):
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    garmin.expired_tokens.add("at-1")
    assert await _run(db_session, user) == {"garmin": "done"}
    assert any(p == "/di-oauth2-service/oauth/token" or "oauth/token" in p for _, p, _b in garmin.calls)
    assert len(garmin.calendar()) == 3


@pytest.mark.parametrize("status", [429, 503])
async def test_a_429_or_a_5xx_stops_the_run_what_was_done_is_kept_never_made_twice(db_session, garmin, status):
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    # the first session's workout goes, its schedule is refused: the run stops
    original = garmin.handler
    count = {"n": 0}

    def flaky(request):
        if "/training-api/" in str(request.url):
            count["n"] += 1
            if count["n"] == 2:
                garmin.calls.append((request.method, "/training-api/(refused)", None))
                return httpx.Response(status)
        return original(request)
    base._transport = httpx.MockTransport(flaky)
    assert await _run(db_session, user) == {"garmin": "later"}
    (rec,) = await _records(db_session, user)
    assert rec.schedule_id is None and len(garmin.workouts) == 1
    base._transport = httpx.MockTransport(original)
    assert await _run(db_session, user) == {"garmin": "done"}
    assert len(garmin.workouts) == 3 and len(garmin.calendar()) == 3, "the first workout scheduled, not made again"


async def test_a_workout_deleted_at_garmin_is_made_again(db_session, garmin):
    user, plan = await _athlete(db_session)
    rows = await _week(db_session, plan)
    await _run(db_session, user)
    wid = _wid(garmin, "Footing 30 min")
    del garmin.workouts[wid]  # the athlete deleted it in Garmin Connect (its schedule with it)
    garmin.schedules = {k: v for k, v in garmin.schedules.items() if v["workoutId"] != wid}
    rows["footing"].minutes = 35
    rows["footing"].structure = cp.default_structure(cp.FOOTING, 35)
    await db_session.commit()
    await _run(db_session, user)
    assert "Footing 35 min" in garmin.calendar().values()


def test_the_task_tries_again_later_on_a_stopped_run(garmin, monkeypatch):
    from app.tasks import official_connectors as tasks

    async def later(user_id):
        return {"garmin": "later"}
    monkeypatch.setattr(tasks, "_watch", later)
    seen = []
    monkeypatch.setattr(wt, "queue", lambda user_id, countdown=60, attempt=1: seen.append((countdown, attempt)))
    tasks.watch_workouts(7, 1)
    tasks.watch_workouts(7, wt.RETRIES + 1)
    assert seen == [(wt.RETRY_S, 2)]


async def test_removing_the_link_deletes_what_was_sent_then_deregisters(db_session, garmin, client):
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    await _run(db_session, user)
    client._transport.app.dependency_overrides[get_current_user] = lambda: user
    async with httpx.AsyncClient(transport=client._transport, base_url="https://test") as c:
        r = await c.post("/connect/garmin/disconnect")
    assert r.status_code == 303
    assert garmin.workouts == {} and garmin.schedules == {} and garmin.deregistered == 1
    assert await _records(db_session, user) == []


async def test_a_deregistration_forgets_what_was_sent_without_calling(db_session, garmin):
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    await _run(db_session, user)
    conn = await base.connection_for(db_session, user.id, "garmin")
    garmin.calls.clear()
    await base.disconnect(db_session, conn, tell_provider=False)
    await db_session.commit()
    assert garmin.training() == [] and await _records(db_session, user) == []
    assert await _run(db_session, user) == {"garmin": "gone"}


# ── the plan: redone, stopped, adjusted; who queues ─────────────────────────

async def _own_plan(client, db, user, days=("1", "3", "5", "6")):
    client._transport.app.dependency_overrides[get_current_user] = lambda: user
    r = await client.post("/coaching/plan", data={"goal": "none", "days": list(days), "long_day": "6", "base": "180"})
    assert r.status_code == 303, r.text
    return (await db.execute(select(CoachingPlan).where(CoachingPlan.user_id == user.id))).scalar_one()


async def _coming(db, user) -> dict[str, str]:
    """{day: the calendar's name} of the sessions the watch should hold now."""
    plan = await co.get_plan(db, user.id)
    rows = await co.sessions_of(db, plan) if plan else []
    c = await co.clock(db, user)
    return {r.day.isoformat(): gt.name(r) for r in wt.eligible(rows, plan, c.today)}


async def test_the_plan_redone_then_stopped_the_watch_follows(db_session, garmin, client):
    user = User(email="stella@x.fr", email_verified=True, firstname="Stella", timezone="UTC")
    db_session.add(user)
    await db_session.flush()
    db_session.add(OfficialConnection(user_id=user.id, provider="garmin", provider_user_id="g-1",
                                      access_token_encrypted=encrypt_secret("at-1"), scopes=" ".join(ALL),
                                      status="active", workouts_on_at=NOW))
    await db_session.commit()
    await _own_plan(client, db_session, user)
    assert garmin.queued, "the plan's own reading queued the sending"
    await wt.run(db_session, user.id)
    assert garmin.calendar() == await _coming(db_session, user) and garmin.calendar()
    garmin.queued.clear()
    await _own_plan(client, db_session, user, days=("0", "2", "4", "6"))  # « Refaire le plan »
    assert garmin.queued
    await wt.run(db_session, user.id)
    assert garmin.calendar() == await _coming(db_session, user)
    garmin.queued.clear()
    r = await client.post("/coaching/stop")
    assert r.status_code == 303 and garmin.queued == [user.id]
    await wt.run(db_session, user.id)
    assert garmin.calendar() == {} and garmin.workouts == {} and await _records(db_session, user) == []


async def test_a_page_reading_queues_only_when_the_sessions_changed(db_session, garmin, client):
    user = User(email="stella@x.fr", email_verified=True, firstname="Stella", timezone="UTC")
    db_session.add(user)
    await db_session.flush()
    db_session.add(OfficialConnection(user_id=user.id, provider="garmin", provider_user_id="g-1",
                                      access_token_encrypted=encrypt_secret("at-1"), scopes=" ".join(ALL),
                                      status="active", workouts_on_at=NOW))
    await db_session.commit()
    await _own_plan(client, db_session, user)
    await wt.run(db_session, user.id)
    garmin.queued.clear()
    assert (await client.get("/coaching")).status_code == 200
    assert garmin.queued == [], "nothing changed: nothing queued"


async def test_an_ai_adjustment_applied_then_undone_reaches_the_watch_both_times(db_session, garmin):
    from app.models.plan_ai import PlanAdjustment
    from app.services import plan_ai

    user, plan = await _athlete(db_session)
    rows = await _week(db_session, plan)
    await _run(db_session, user)
    row = rows["footing"]
    before = plan_ai.snapshot(row)
    # the adjustment as plan_ai.apply writes it: the session changed and marked
    row.minutes, row.structure = 40, {**cp.default_structure(cp.FOOTING, 40), plan_ai.AI_KEY: {"by": "test"}}
    co.touch(row, NOW)
    adj = PlanAdjustment(user_id=user.id, plan_id=plan.id, session_id=row.id, trigger="activity", action="duration",
                         day=row.day, before=before, after=plan_ai.snapshot(row), reason="Test.")
    db_session.add(adj)
    await db_session.commit()
    garmin.queued.clear()
    assert await wt.check(db_session, user.id, NOW) is True and garmin.queued == [user.id]
    garmin.calls.clear()
    await _run(db_session, user)
    assert garmin.training() == [("PUT", f"/training-api/workout/{_wid(garmin, 'Footing 40 min')}")]
    await plan_ai.undo(db_session, user, adj.id, NOW)
    await db_session.commit()
    garmin.calls.clear()
    await _run(db_session, user)
    assert garmin.training() == [("PUT", f"/training-api/workout/{_wid(garmin, 'Footing 30 min')}")]
    assert "Footing 30 min" in garmin.calendar().values()


async def test_the_follower_never_queues_and_never_sees_the_watch(db_session, garmin, client):
    athlete = User(email="stella@x.fr", email_verified=True, firstname="Stella", timezone="UTC")
    follower = User(email="florent@x.fr", email_verified=True, firstname="Florent", timezone="UTC")
    db_session.add_all([athlete, follower])
    await db_session.flush()
    db_session.add(OfficialConnection(user_id=athlete.id, provider="garmin", provider_user_id="g-1",
                                      access_token_encrypted=encrypt_secret("at-1"), scopes=" ".join(ALL),
                                      status="active", workouts_on_at=NOW))
    await db_session.commit()
    plan = await _own_plan(client, db_session, athlete)
    await wt.run(db_session, athlete.id)
    from app.models.coaching import CoachingLink
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=follower.id))
    rows = await co.sessions_of(db_session, plan)
    first = next(r for r in rows if r.status == co.PLANNED and r.day > TODAY_REAL())
    await db_session.commit()
    # the athlete's own day says it
    client._transport.app.dependency_overrides[get_current_user] = lambda: athlete
    own = (await client.get(f"/coaching?jour={first.day.isoformat()}")).text
    assert "Sur ta montre Garmin" not in own and "sur ma montre" not in own, "sending: nothing said, nothing to do"
    # the follower edits a session: nothing queued from their request, nothing of the watch on their page
    garmin.queued.clear()
    client._transport.app.dependency_overrides[get_current_user] = lambda: follower
    page = (await client.get(f"/coaching/athletes/{athlete.id}?jour={first.day.isoformat()}")).text
    assert "Sur ta montre Garmin" not in page and "sur ma montre" not in page
    r = await client.post(f"/coaching/athletes/{athlete.id}/sessions/{first.id}/edit",
                          data={"kind": cp.FOOTING, "minutes": str(first.minutes + 10)})
    assert r.status_code in (200, 303), r.text
    assert garmin.queued == []
    # the hourly round finds it
    from app.tasks.official_connectors import watch_round
    assert await watch_round(db_session) == 1 and garmin.queued == [athlete.id]


def TODAY_REAL() -> date:  # noqa: N802 - the pages read the real clock
    return datetime.now(timezone.utc).date()


# ── off, the account, the export, the migration ─────────────────────────────

async def test_off_nothing_exists(db_session, garmin, client, monkeypatch):
    monkeypatch.setattr(settings, "GARMIN_TRAINING_ENABLED", False)
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    assert await wt.run(db_session, user.id, now=NOW) == {} and garmin.calls == []
    client._transport.app.dependency_overrides[get_current_user] = lambda: user
    page = (await client.get("/settings")).text
    assert "garmin-workouts" not in page and "montre Garmin" not in page
    assert (await client.post("/connect/garmin/workouts", data={"value": "on"})).status_code in (404, 405)
    privacy = (await client.get("/privacy")).text
    assert "séances de ton plan à ton compte Garmin Connect" not in privacy
    assert "connexion officielle" in privacy
    monkeypatch.setattr(settings, "GARMIN_TRAINING_ENABLED", True)
    privacy = (await client.get("/privacy")).text
    assert "PaceForge envoie aussi les séances de ton plan à ton compte Garmin Connect" in privacy
    assert privacy.count("connexion officielle") == 1, "Garmin's paragraph alone, its other states kept"


async def test_the_garmin_row_says_it_only_while_garmin_does_not_grant_it_and_leads_to_the_consent(db_session, garmin, client):
    user = User(email="stella@x.fr", email_verified=True, firstname="Stella", timezone="UTC")
    db_session.add(user)
    await db_session.flush()
    db_session.add(OfficialConnection(user_id=user.id, provider="garmin", provider_user_id="g-1",
                                      access_token_encrypted=encrypt_secret("at-1"), scopes="ACTIVITY_EXPORT",
                                      status="active"))
    await db_session.commit()
    await _own_plan(client, db_session, user)
    # one place: Réglages › Connexions › Garmin (Coaching's former options line is gone with the options)
    assert "/connect/garmin?next=workouts" not in (await client.get("/coaching")).text
    page = (await client.get("/settings")).text
    assert 'href="/connect/garmin?next=workouts"' in page and ">Envoyer mes séances sur ma montre</a>" in page
    assert "À autoriser" not in page


async def test_the_account_deleted_takes_the_sessions_sent_with_it(committing_session, garmin):
    db = committing_session
    user, plan = await _athlete(db)
    await _week(db, plan)
    await wt.run(db, user.id, now=NOW)
    assert garmin.workouts
    from app.routers.settings import _revoke_links
    await _revoke_links(db, user)
    await db.execute(sa.delete(User).where(User.id == user.id))
    await db.commit()
    assert garmin.workouts == {} and garmin.deregistered == 1
    assert (await db.execute(select(sa.func.count()).select_from(WatchWorkout))).scalar() == 0


async def test_the_export_lists_what_was_sent(db_session, garmin):
    from app.services import data_export

    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    await wt.run(db_session, user.id, now=NOW)
    rows = []
    async for batch in data_export._batches(db_session, WatchWorkout, user.id):
        rows += batch
    assert len(rows) == 3 and {"session_id", "day", "workout_id", "schedule_id", "created_at"} <= set(rows[0])
    links = await data_export.connections(db_session, user)
    assert links["connexions_officielles"][0]["workouts_on_at"]
    assert "seances_montre.json" in data_export.README


def test_the_migration_round_trips_on_the_single_head():
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory

    spec = importlib.util.spec_from_file_location("mig_watch", ROOT / "alembic/versions/e6f7a8b9c0d1_watch_workouts.py")
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    # a single head; the watch workouts' revision is still in the chain (later tables only stack on it)
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1 and mig.down_revision == "d5e6f7a8b9c1"
    assert mig.revision in {r.revision for r in script.walk_revisions()}
    eng = sa.create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE coaching_sessions (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE official_connections (id INTEGER PRIMARY KEY, scopes TEXT)"))
        c.execute(sa.text("INSERT INTO official_connections (id, scopes) VALUES (1, 'ACTIVITY_EXPORT')"))

        def run(fn):
            with Operations.context(MigrationContext.configure(c)):
                fn()
        run(mig.upgrade)
        cols = {x["name"] for x in sa.inspect(c).get_columns("official_connections")}
        assert {"workouts_on_at", "workouts_claimed_at"} <= cols
        assert c.execute(sa.text("SELECT workouts_on_at FROM official_connections")).scalar() is None, "off for all"
        assert "watch_workouts" in sa.inspect(c).get_table_names()
        run(mig.downgrade)
        assert "watch_workouts" not in sa.inspect(c).get_table_names()
        assert "workouts_on_at" not in {x["name"] for x in sa.inspect(c).get_columns("official_connections")}


# ── the tour of 25 Dec 2026: one session never holds back the others, nothing fails in silence ──

def _refusing(garmin, name: str):
    original = garmin.handler

    def handler(request):
        if request.method in ("POST", "PUT") and "/training-api/workout" in str(request.url) \
                and json.loads(request.content).get("workoutName") == name:
            return httpx.Response(400, json={"message": "bad step"})
        return original(request)
    return httpx.MockTransport(handler)


async def test_a_session_garmin_refuses_never_holds_back_the_others_and_is_said_once(db_session, garmin, caplog):
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    monkey = base._transport
    wt._said.clear()
    base._transport = _refusing(garmin, "Footing 30 min")
    assert await _run(db_session, user) == {"garmin": "partial"}
    assert len(garmin.calendar()) == 2 and "Footing 30 min" not in garmin.calendar().values()
    assert await _run(db_session, user) == {"garmin": "partial"}
    assert [r.levelname for r in caplog.records if "refused session" in r.message] == ["ERROR", "WARNING"]
    base._transport = monkey
    assert await _run(db_session, user) == {"garmin": "done"}
    assert len(garmin.calendar()) == 3


async def test_a_session_left_without_its_day_is_seen_by_the_hourly_look(db_session, garmin):
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    await _run(db_session, user)
    rows = await co.sessions_of(db_session, plan)
    assert not await wt.stale(db_session, user.id, rows, plan, TODAY)
    (await _records(db_session, user))[0].schedule_id = None
    await db_session.commit()
    assert await wt.stale(db_session, user.id, rows, plan, TODAY)


async def test_a_watch_that_fails_never_stops_the_next_one(db_session, garmin, monkeypatch):
    user, _plan = await _athlete(db_session)
    seen = []

    async def target(db, user_id, provider, now=None):
        seen.append(provider)
        if provider == "garmin":
            raise RuntimeError("x")
        return "done"
    monkeypatch.setattr(wt, "enabled", lambda provider="garmin": True)
    monkeypatch.setattr(wt, "run_target", target)
    assert await wt.run(db_session, user.id) == {"garmin": "failed", "wahoo": "done", "mywhoosh": "done"}


async def test_the_garmin_row_says_how_many_sessions_garmin_holds(db_session, garmin, client, monkeypatch):
    user, plan = await _athlete(db_session)
    await _week(db_session, plan)
    monkeypatch.setattr(wt, "_today", lambda: TODAY)
    client._transport.app.dependency_overrides[get_current_user] = lambda: user
    assert "data-watch-sent" not in (await client.get("/settings")).text
    await _run(db_session, user)
    page = (await client.get("/settings")).text
    assert "<span>Séances à venir envoyées</span><b>3</b>" in page
    assert "Synchronise ta montre avec Garmin Connect" in page
