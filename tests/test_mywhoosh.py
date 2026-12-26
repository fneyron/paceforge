"""Zwift and MyWhoosh through Intervals.icu (app/connectors/mywhoosh, a target of services/watch_targets): off, nothing shows; on,
the OAuth flow, the workout of each kind of ride, only the plan's rides of the next 7 days sent, kept in step with the
plan, the link withdrawn or removed, Réglages and the privacy page. Intervals.icu is a fake that answers as its
OpenAPI says (read 22 Dec 2026)."""
import json
import xml.etree.ElementTree as ET
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select

from app import connectors
from app.config import settings
from app.connectors import base, mywhoosh
from app.crypto import decrypt_secret, encrypt_secret
from app.models import CoachingPlan, OfficialConnection, User, WatchWorkout
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import watch_targets as wt
from tests.test_watch_targets import NOW, TODAY, _row, _session, web  # noqa: F401 (fixture)

ICU = "https://intervals.icu"


class FakeIntervals:
    """The athlete's calendar: {event id: event}, an event found again by its external_id."""

    def __init__(self):
        self.events: dict[int, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.next_id = 500
        self.status = 0  # answered to every API call when set
        self.disconnected = 0
        self.scope = "CALENDAR:WRITE"

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        if path == "/api/oauth/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            assert form == {"client_id": "icu-client", "client_secret": "icu-secret", "code": "c0de"}
            return httpx.Response(200, json={"token_type": "Bearer", "access_token": "at-1", "scope": self.scope,
                                             "athlete": {"id": "i42", "name": "Stella"}})
        assert request.headers["authorization"] == "Bearer at-1"
        if self.status:
            return httpx.Response(self.status, json={"error": "x"})
        if path == "/api/v1/disconnect-app":
            self.disconnected += 1
            return httpx.Response(200)
        if request.method == "POST":
            assert path == "/api/v1/athlete/0/events/bulk" and request.url.params["upsert"] == "true"
            out = []
            for event in json.loads(request.content):
                known = [i for i, e in self.events.items() if e["external_id"] == event["external_id"]]
                self.next_id += 1
                i = known[0] if known else self.next_id
                self.events[i] = event
                out.append({**event, "id": i})
            return httpx.Response(200, json=out)
        i = int(path.rsplit("/", 1)[1])
        return httpx.Response(200 if self.events.pop(i, None) else 404)

    def days(self) -> list[str]:
        return sorted(e["start_date_local"][:10] for e in self.events.values())


@pytest.fixture
def icu(monkeypatch) -> FakeIntervals:
    fake = FakeIntervals()
    monkeypatch.setattr(settings, "INTERVALS_ENABLED", True)
    monkeypatch.setattr(settings, "INTERVALS_CLIENT_ID", "icu-client")
    monkeypatch.setattr(settings, "INTERVALS_CLIENT_SECRET", "icu-secret")
    monkeypatch.setattr(base, "_transport", httpx.MockTransport(fake.handler))
    monkeypatch.setattr(wt, "_today", lambda: NOW.date())
    fake.queued = []
    monkeypatch.setattr(wt, "queue", lambda user_id, **_: fake.queued.append(user_id))

    async def targets(db, user):
        return None, None
    monkeypatch.setattr(wt, "targets_of", targets)
    return fake


async def _athlete(db, linked: bool = True) -> tuple[User, CoachingPlan]:
    user = User(email="stella@x.fr", email_verified=True, firstname="Stella", timezone="UTC")
    db.add(user)
    await db.flush()
    plan = CoachingPlan(user_id=user.id, days="1,3,5,6", long_day=6, base_minutes=240, sport=cp.BIKE,
                        start_monday=cp.monday_of(TODAY), generated_at=NOW)
    db.add(plan)
    if linked:
        db.add(OfficialConnection(user_id=user.id, provider="mywhoosh", provider_user_id="i42",
                                  access_token_encrypted=encrypt_secret("at-1"), scopes="CALENDAR:WRITE",
                                  status="active", workouts_on_at=NOW))
    await db.commit()
    return user, plan


def _ride(plan, days: int, minutes: int = 90, **kw):
    return _session(plan, TODAY + timedelta(days=days), cp.FOOTING, minutes, cp.with_sport(cp.steady(minutes, 2), cp.BIKE),
                    **kw)


async def _records(db, user) -> list[WatchWorkout]:
    return list((await db.scalars(select(WatchWorkout).where(WatchWorkout.user_id == user.id)
                                  .execution_options(populate_existing=True))).all())


# ── the workout ─────────────────────────────────────────────────────────────

def _steps(row) -> list[tuple[int, float]]:
    root = ET.fromstring(mywhoosh.workout(row)["file_contents"])
    assert root.tag == "workout_file" and root.findtext("sportType") == "bike" and not root.findtext("description")
    assert {s.tag for s in root.find("workout")} == {"SteadyState"}
    return [(int(s.get("Duration")), float(s.get("Power"))) for s in root.find("workout")]


def test_an_interval_ride_is_written_step_by_step_in_share_of_the_ftp():
    kind, minutes, seuil = cp.quality_session("v_seuil", 3)
    row = _row(kind, minutes, seuil)
    steps = _steps(row)
    assert steps[1:6] == [(480, 0.98), (120, 0.5), (480, 0.98), (120, 0.5), (480, 0.98)]
    assert steps[0] == (cp.WARM_UP * 60, 0.66) and steps[-1][1] == 0.5  # no recovery after the last effort
    assert sum(s for s, _ in steps) == minutes * 60
    event = mywhoosh.workout(row)
    assert event["external_id"] == "paceforge-1" and event["category"] == "WORKOUT" and event["type"] == "Ride"
    assert event["start_date_local"] == f"{TODAY.isoformat()}T00:00:00" and event["name"]
    assert "description" not in event  # Intervals.icu would read it as steps
    assert mywhoosh.power(4) == 1.13


def test_only_the_plans_own_rides_are_sent():
    ride = cp.with_sport(cp.steady(60, 2), cp.BIKE)
    assert mywhoosh.sends(_row(cp.FOOTING, 60, ride))
    assert _steps(_row(cp.FOOTING, 60, ride)) == [(3600, 0.66)]
    assert not mywhoosh.sends(_row(cp.FOOTING, 60))  # a run
    assert not mywhoosh.sends(_row(cp.RACE, 60, ride))
    assert not mywhoosh.sends(_row(cp.FOOTING, 60, {**ride, "key": cp.EVENT_KEY}))
    assert not mywhoosh.sends(_row(cp.QUALITY, 60, {**ride, "key": cp.DECLARED_KEY}))


# ── the sending ─────────────────────────────────────────────────────────────

async def test_the_rides_of_the_next_7_days_follow_the_plan(db_session, icu):
    user, plan = await _athlete(db_session)
    today, soon, last = _ride(plan, 0), _ride(plan, 2), _ride(plan, 6)
    run = _session(plan, TODAY + timedelta(days=3), cp.FOOTING, 30)
    db_session.add_all([today, soon, last, run, _ride(plan, 7)])
    await db_session.commit()
    assert await wt.run(db_session, user.id, now=NOW) == {"mywhoosh": "done"}
    assert icu.days() == [(TODAY + timedelta(days=d)).isoformat() for d in (0, 2, 6)]
    icu.calls.clear()
    assert await wt.run(db_session, user.id, now=NOW) == {"mywhoosh": "idle"} and not icu.calls

    # one done, one moved, one cancelled
    today.status, soon.day = co.DONE, TODAY + timedelta(days=4)
    await db_session.delete(last)
    await db_session.commit()
    assert await wt.stale(db_session, user.id, await co.sessions_of(db_session, plan), plan, TODAY)
    await wt.run(db_session, user.id, now=NOW)
    assert icu.days() == [(TODAY + timedelta(days=d)).isoformat() for d in (0, 4)]  # the one done stays there
    assert [w.day for w in await _records(db_session, user)] == [TODAY + timedelta(days=4)]


async def test_a_ride_deleted_at_intervals_comes_back_only_when_it_changes(db_session, icu):
    user, plan = await _athlete(db_session)
    ride = _ride(plan, 1)
    db_session.add(ride)
    await db_session.commit()
    await wt.run(db_session, user.id, now=NOW)
    icu.events.clear()
    await wt.run(db_session, user.id, now=NOW)
    assert not icu.events
    ride.minutes, ride.structure = 60, cp.with_sport(cp.steady(60, 2), cp.BIKE)
    await db_session.commit()
    await wt.run(db_session, user.id, now=NOW)
    ((event_id, event),) = icu.events.items()
    assert 'Duration="3600"' in event["file_contents"]
    assert [w.workout_id for w in await _records(db_session, user)] == [event_id]


async def test_a_busy_service_waits_and_an_access_withdrawn_asks_to_reconnect(db_session, icu):
    user, plan = await _athlete(db_session)
    db_session.add(_ride(plan, 1))
    await db_session.commit()
    icu.status = 429
    assert await wt.run(db_session, user.id, now=NOW) == {"mywhoosh": "later"}
    icu.status = 401
    assert await wt.run(db_session, user.id, now=NOW) == {"mywhoosh": "reauth"}
    conn = await base.connection_for(db_session, user.id, "mywhoosh")
    await db_session.refresh(conn)
    assert conn.status == base.REAUTH and conn.last_error == mywhoosh.EXPIRED
    assert not await _records(db_session, user)


# ── the pages ───────────────────────────────────────────────────────────────

async def test_off_nothing_shows(web, db_session):  # noqa: F811
    user, _ = await _athlete(db_session, linked=False)
    client = web.as_(user)
    assert not connectors.ready("mywhoosh") and not wt.enabled("mywhoosh")
    assert (await client.get("/connect/mywhoosh")).status_code == 404
    for page in ("/settings", "/privacy"):
        text = (await client.get(page)).text
        assert "MyWhoosh" not in text and "Zwift" not in text


async def test_connecting_sending_and_disconnecting(web, db_session, icu):  # noqa: F811
    user, plan = await _athlete(db_session, linked=False)
    client = web.as_(user)
    page = (await client.get("/settings")).text
    assert 'id="official-mywhoosh"' in page and 'href="/connect/mywhoosh"' in page and "event.mywhoosh.com" in page
    row = page.split('id="official-mywhoosh"')[1].split("</details>")[0]  # one row, one link, for the two apps
    assert "Zwift et MyWhoosh</span>" in row and "Réglages › Zwift › Connect" in row
    assert row.count('href="/connect/') == 1 and "intervals.icu/settings" in row
    r = await client.get("/connect/mywhoosh")
    asked = urlsplit(r.headers["location"])
    q = {k: v[0] for k, v in parse_qs(asked.query).items()}
    assert f"{asked.scheme}://{asked.netloc}{asked.path}" == f"{ICU}/oauth/authorize"
    assert q["scope"] == "CALENDAR:WRITE" and q["redirect_uri"].endswith("/connect/mywhoosh/callback")
    r = await client.get("/connect/mywhoosh/callback", params={"code": "c0de", "state": q["state"]})
    assert r.status_code == 303 and r.headers["location"].endswith("#official-mywhoosh")
    conn = await base.connection_for(db_session, user.id, "mywhoosh")
    assert conn.provider_user_id == "i42" and decrypt_secret(conn.access_token_encrypted) == "at-1"
    assert conn.workouts_on_at is not None and icu.queued == [user.id]  # sent without waiting for the hourly round

    db_session.add(_ride(plan, 1))  # only now: the page above reads the plan at today's real date
    await db_session.commit()
    await wt.run(db_session, user.id, now=NOW)
    page = (await client.get("/settings")).text
    assert "Intervals.icu relié" in page and "<span>Séances vélo à venir envoyées</span><b>1</b>" in page
    assert "Dernières données reçues" not in page.split('id="official-mywhoosh"')[1].split("</details>")[0]
    assert "dossier Intervals.icu" in page and "relie Strava dans Zwift ou MyWhoosh" in page
    privacy = (await client.get("/privacy")).text
    assert "calendrier, rien d’autre" in privacy and "si tu relies Zwift ou MyWhoosh" in privacy

    r = await client.post("/connect/mywhoosh/disconnect")
    assert r.status_code == 303 and not icu.events and icu.disconnected == 1
    assert await base.connection_for(db_session, user.id, "mywhoosh") is None
    assert not await _records(db_session, user)


async def test_the_calendar_refused_is_said_and_sends_nothing(web, db_session, icu):  # noqa: F811
    user, plan = await _athlete(db_session)
    conn = await base.connection_for(db_session, user.id, "mywhoosh")
    conn.scopes, conn.workouts_on_at = "ACTIVITY:READ", None
    db_session.add(_ride(plan, 1))
    await db_session.commit()
    assert await wt.run(db_session, user.id, now=NOW) == {"mywhoosh": "refused"} and not icu.events
    assert "n’autorise pas PaceForge à écrire" in (await web.as_(user).get("/settings")).text
