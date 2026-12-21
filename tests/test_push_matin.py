"""« Séance du jour » by push, as the plan reads it that morning (owner, 2026-12-21: « Notification du matin à jour.
« Séance du jour » annonce la séance telle que le plan l'a ajustée le matin même, et plus celle de votre dernière
ouverture de l'app. vas y »): services/push_matin, push_tokens.morning."""
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import delete, select

from app.models.health import HealthMetric
from app.models.push import PushToken
from app.services import coaching_plan as cp
from app.services import coaching_today as ct
from app.services import push_matin as pm
from app.services import push_ressenti as pr
from tests.test_coaching import _as, _plan, _rows, people  # noqa: F401
from tests.test_coaching_form import _wednesday
from tests.test_coaching_goal import clock  # noqa: F401

TOKEN = "ExponentPushToken[abcdefghij0123456789]"


def _sent(monkeypatch) -> list[dict]:
    sent: list[dict] = []

    async def fake_send(messages):
        sent.extend(messages)
        return []
    monkeypatch.setattr(pr, "send", fake_send)
    return sent


def _at(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), UTC)  # the test athletes are on UTC


async def test_the_morning_sends_todays_session_once(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    plan = await _plan(client, db_session, athlete)
    first = next(r for r in await _rows(db_session, athlete) if r.status == "planned" and r.day > clock.day)
    clock.day = first.day
    await pr.register(db_session, athlete.id, TOKEN, "ios", morning=True)
    sent = _sent(monkeypatch)
    assert await pm.morning(db_session, plan, athlete, _at(first.day, 7, 20)) == 0, "before 7:30"
    assert await pm.morning(db_session, plan, athlete, _at(first.day, 7, 34)) == 1
    today = next(r for r in await _rows(db_session, athlete) if r.day == first.day and r.status == "planned")
    assert sent == [{"to": TOKEN, "title": "Séance du jour", "body": ct._name(today),
                     "data": {"url": pr.link(f"/coaching?d={first.day.isoformat()}")}, "sound": "default"}]
    assert await pm.morning(db_session, plan, athlete, _at(first.day, 7, 44)) == 0, "never twice the same morning"
    assert plan.morning_push_on == first.day
    assert len(sent) == 1


async def test_a_rest_day_an_older_build_or_too_late_sends_nothing(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    plan = await _plan(client, db_session, athlete)
    rows = await _rows(db_session, athlete)
    planned = {r.day for r in rows if r.status == "planned"}
    rest = next(clock.day + timedelta(days=i) for i in range(1, 8) if clock.day + timedelta(days=i) not in planned)
    work = min(d for d in planned if d > rest)
    sent = _sent(monkeypatch)
    await pr.register(db_session, athlete.id, TOKEN, "ios")  # an older build: it schedules its own reminder
    clock.day = work
    assert await pm.morning(db_session, plan, athlete, _at(work, 7, 34)) == 0
    assert plan.morning_push_on is None
    await pr.register(db_session, athlete.id, TOKEN, "ios", morning=True)
    assert await pm.morning(db_session, plan, athlete, _at(work, 11, 4)) == 0, "past 11:00: not announced at lunch"
    clock.day = rest
    assert await pm.morning(db_session, plan, athlete, _at(rest, 7, 34)) == 0, "a rest day"
    assert plan.morning_push_on == rest and sent == []


async def test_a_low_morning_announces_the_lightened_session(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    plan = await _wednesday(client, db_session, athlete, clock, low=True, on=False)
    before = next(r for r in await _rows(db_session, athlete) if r.day == clock.day)
    assert before.kind == cp.QUALITY and before.form is None, "Wednesday's quality session, as the app last saw it"
    plan.form_on_at = _at(clock.day, 3)  # turned on: the page has not been opened since
    await db_session.flush()
    await pr.register(db_session, athlete.id, TOKEN, "ios", morning=True)
    sent = _sent(monkeypatch)
    assert await pm.morning(db_session, plan, athlete, _at(clock.day, 7, 34)) == 1
    today = next(r for r in await _rows(db_session, athlete) if r.day == clock.day and r.status == "planned")
    assert today.form == cp.LIGHTENED and today.kind == cp.FOOTING
    assert sent[0]["body"] == ct._name(today) and sent[0]["body"].startswith("Footing")
    for word in ("allégée", "récupération", "forme"):
        assert word not in sent[0]["body"].lower(), "nothing about health on the lock screen"


async def test_the_night_is_waited_for_until_nine(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    plan = await _wednesday(client, db_session, athlete, clock, low=True, on=False)
    plan.form_on_at = _at(clock.day, 3)
    await db_session.execute(delete(HealthMetric).where(HealthMetric.user_id == athlete.id,
                                                        HealthMetric.date >= clock.day - timedelta(days=1)))
    await pr.register(db_session, athlete.id, TOKEN, "ios", morning=True)
    sent = _sent(monkeypatch)
    assert await pm.morning(db_session, plan, athlete, _at(clock.day, 7, 34)) == 0, "the watch has not synced yet"
    assert plan.morning_push_on is None
    assert await pm.morning(db_session, plan, athlete, _at(clock.day, 9, 4)) == 1, "no longer waited for after 9:00"
    assert len(sent) == 1


async def test_the_round_and_the_phone_saying_it_takes_it(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    await _plan(client, db_session, people.outsider)  # no phone: never read
    first = next(r for r in await _rows(db_session, athlete) if r.status == "planned" and r.day > clock.day)
    clock.day = first.day
    r = await _as(client, athlete).post("/coaching/push", json={"token": TOKEN, "platform": "ios", "morning": True})
    assert r.status_code == 200
    assert (await db_session.scalar(select(PushToken))).morning is True
    sent = _sent(monkeypatch)
    assert await pm.run(db_session, _at(first.day, 7, 34)) == 1
    assert [m["to"] for m in sent] == [TOKEN]
    # the same phone back on an older build: it schedules its own again, the server stops
    await _as(client, athlete).post("/coaching/push", json={"token": TOKEN, "platform": "ios"})
    row = await db_session.scalar(select(PushToken).execution_options(populate_existing=True))
    assert row.morning is False


def test_the_round_is_scheduled():
    from app import features

    assert features.coaching_beat_schedule()["push-morning"]["task"] == "paceforge.push_morning"
