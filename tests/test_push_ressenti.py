"""« C'était comment ? » by push as soon as a run is detected (owner, 2026-12-20: « Met les notification des appli
quand une séance est détecté non ? Pour le ressenti ? »): services/push_ressenti, POST /coaching/push, sign-out."""
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select

from app.models.push import PushToken
from app.services import push_ressenti as pr
from tests.test_coaching import _as, _plan, _rows, _run, people  # noqa: F401
from tests.test_coaching_goal import clock  # noqa: F401

TOKEN = "ExponentPushToken[abcdefghij0123456789]"


async def test_the_phone_registers_its_token(client, people, db_session):
    athlete = people.athlete
    r = await _as(client, athlete).post("/coaching/push", json={"token": TOKEN, "platform": "ios"})
    assert r.status_code == 200
    rows = (await db_session.scalars(select(PushToken))).all()
    assert [(t.user_id, t.token, t.platform) for t in rows] == [(athlete.id, TOKEN, "ios")]
    # the same phone, another account signed in: the token follows it
    await _as(client, people.coach).post("/coaching/push", json={"token": TOKEN, "platform": "ios"})
    rows = (await db_session.scalars(select(PushToken).execution_options(populate_existing=True))).all()
    assert [t.user_id for t in rows] == [people.coach.id]
    bad = await client.post("/coaching/push", json={"token": "ExponentPushToken[x\"]", "platform": "ios"})
    assert bad.status_code == 422


async def test_a_sign_out_on_the_phone_forgets_it(client, people, db_session):
    await pr.register(db_session, people.athlete.id, TOKEN, "ios")
    await pr.forget(db_session, "ExponentPushToken%5Babcdefghij0123456789%5D")  # as the page's cookie holds it
    assert (await db_session.scalars(select(PushToken))).all() == []


async def test_a_run_detected_asks_once(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    first = next(r for r in await _rows(db_session, athlete) if r.status == "planned" and r.day >= clock.day)
    clock.day = first.day
    await pr.register(db_session, athlete.id, TOKEN, "ios")
    db_session.add(_run(athlete, first.day, first.minutes, 1))
    await db_session.flush()
    sent: list[list[dict]] = []

    async def fake_send(messages):
        sent.append(messages)
        return []
    monkeypatch.setattr(pr, "send", fake_send)
    now = datetime.combine(first.day, time(9), UTC)
    assert await pr.ask_after_run(db_session, athlete.id, now) == 1
    msg = sent[0][0]
    assert msg["to"] == TOKEN and msg["title"] == "C’était comment ?"
    await db_session.refresh(first)
    assert first.activity_id and msg["data"]["url"] == pr.link(f"/activity/{first.activity_id}#ressenti")
    assert msg["data"]["url"].startswith(("http://", "https://")), "a bare path opened nothing on the phone"
    assert await pr.ask_after_run(db_session, athlete.id, now + timedelta(minutes=5)) == 0, "never twice"
    assert len(sent) == 1


async def test_only_the_run_just_arrived_is_asked_about(client, people, db_session, clock, monkeypatch):
    """Owner, 21 Dec 2026: two « C'était comment ? » after one evening run, the second about the day before's run,
    still unanswered. A push asks only about a session whose run just arrived."""
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    first = next(r for r in await _rows(db_session, athlete) if r.status == "planned" and r.day >= clock.day)
    clock.day = first.day + timedelta(days=1)
    await pr.register(db_session, athlete.id, TOKEN, "ios")
    db_session.add(_run(athlete, first.day, first.minutes, 3))  # yesterday's run, its ressenti never said
    await db_session.flush()
    sent: list[list[dict]] = []

    async def fake_send(messages):
        sent.append(messages)
        return []
    monkeypatch.setattr(pr, "send", fake_send)
    evening = datetime.combine(clock.day, time(18), UTC)
    assert await pr.ask_after_run(db_session, athlete.id, evening) == 0, "yesterday's run is no news"
    assert sent == []


async def test_no_phone_or_no_run_no_push(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    await _plan(client, db_session, athlete)

    async def boom(messages):
        raise AssertionError("nothing to send")
    monkeypatch.setattr(pr, "send", boom)
    assert await pr.ask_after_run(db_session, athlete.id) == 0, "no phone"
    await pr.register(db_session, athlete.id, TOKEN, "ios")
    assert await pr.ask_after_run(db_session, athlete.id) == 0, "no run linked to a session"


async def test_a_dead_token_is_dropped(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    first = next(r for r in await _rows(db_session, athlete) if r.status == "planned" and r.day >= clock.day)
    clock.day = first.day
    await pr.register(db_session, athlete.id, TOKEN, "ios")
    db_session.add(_run(athlete, first.day, first.minutes, 2))
    await db_session.flush()

    async def gone(messages):
        return [m["to"] for m in messages]
    monkeypatch.setattr(pr, "send", gone)
    await pr.ask_after_run(db_session, athlete.id, datetime.combine(first.day, time(9), UTC))
    assert (await db_session.scalars(select(PushToken))).all() == []


async def test_expo_tickets_read(monkeypatch):
    import httpx

    def handler(request):
        return httpx.Response(200, json={"data": [{"status": "ok", "id": "x"},
                                                  {"status": "error", "details": {"error": "DeviceNotRegistered"}}]})
    real = httpx.AsyncClient
    monkeypatch.setattr(pr.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler)))
    dead = await pr.send([{"to": "ExponentPushToken[aaaaaaaaaaaa]"}, {"to": "ExponentPushToken[bbbbbbbbbbbb]"}])
    assert dead == ["ExponentPushToken[bbbbbbbbbbbb]"]


async def test_a_new_run_queues_the_question(committing_session, push_queued):
    from app.models.activity import Activity
    from app.models.user import User

    db = committing_session
    user = User(email="push@x.fr", email_verified=True, timezone="UTC")
    db.add(user)
    await db.commit()
    start = datetime.now(UTC) - timedelta(hours=1)
    db.add(Activity(user_id=user.id, strava_activity_id=990001, name="Sortie", sport_type="Run", start_date=start,
                    distance=8000, moving_time=2700, elapsed_time=2760, raw_data={}))
    await db.commit()
    assert push_queued == [user.id]
