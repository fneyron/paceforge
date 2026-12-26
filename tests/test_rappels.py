"""The reminders that run after the athlete (owner, 2026-12-26: « Met des rappels pour les courses entraînement etc »,
« Il faut que ce soit fun », « Et harceler un peu le user pour qu'il fasse sa séance »): services/rappels."""
import re
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select

from app.models.notification import Notification
from app.services import coaching_plan as cp
from app.services import coaching_view as cv
from app.services import notifications as nt
from app.services import push_matin as pm
from app.services import push_ressenti as pr
from app.services import rappels as rp
from app.services.viz import hm
from tests.test_coaching import _as, _past_session, _plan, _rows, people  # noqa: F401
from tests.test_coaching_goal import _race, clock  # noqa: F401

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


async def _notes(db, user) -> list[Notification]:
    return list((await db.scalars(select(Notification).where(Notification.user_id == user.id)
                                  .order_by(Notification.id).execution_options(populate_existing=True))).all())


async def _session_day(client, db, athlete, clock):
    """A plan, a phone, and « today » set on its first day with a session to do."""
    plan = await _plan(client, db, athlete)
    first = next(r for r in await _rows(db, athlete) if r.status == "planned" and r.day > clock.day
                 and r.kind != cp.RACE)
    clock.day = first.day
    await pr.register(db, athlete.id, TOKEN, "ios", morning=True)
    return plan, first


async def test_a_session_still_to_do_is_asked_for_twice_then_no_more(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    _, first = await _session_day(client, db_session, athlete, clock)
    sent = _sent(monkeypatch)
    day = first.day
    assert await rp.run(db_session, _at(day, 12, 0)) == 0, "not at lunch"
    assert await rp.run(db_session, _at(day, 17, 20)) == 0
    assert await rp.run(db_session, _at(day, 17, 34)) == 1
    assert await rp.run(db_session, _at(day, 17, 44)) == 0, "once"
    assert await rp.run(db_session, _at(day, 20, 4)) == 1
    assert await rp.run(db_session, _at(day, 20, 14)) == 0
    assert await rp.run(db_session, _at(day, 21, 40)) == 0
    one, two = await _notes(db_session, athlete)
    assert (one.kind, one.key, two.key) == ("seance", f"relance:{day.isoformat()}:1", f"relance:{day.isoformat()}:2")
    said = f"{cv.session_name(first)} {hm(first.minutes)}"
    assert (two.title, two.body) in [(t, b.format(s=said)) for t, b in rp.FIRST]
    assert (one.title, one.body) == (rp.CALL[0], rp.CALL[1].format(s=said)), "first the coach rings, before it"
    assert one.path == "/coaching?appel=1"
    assert "déplace" in one.body, "the call names the way out"
    assert two.path == f"/coaching?d={day.isoformat()}#seance-du-jour" and not two.mail
    assert await nt.send_due(db_session, _at(day, 20, 5)) == 2
    assert [m["title"] for m in sent] == [one.title, two.title]
    assert sent[1]["data"]["url"].endswith(two.path), "the installed apps open it: a /coaching address"
    assert sent[0]["data"]["url"].endswith("/coaching?appel=1")


async def test_the_coachs_call_names_the_session_and_its_answers(client, people, db_session, clock):
    athlete = people.athlete
    c = _as(client, athlete)
    assert (await c.get("/coaching/appel")).status_code == 204, "no plan: nothing to say"
    _, first = await _session_day(client, db_session, athlete, clock)
    r = await c.get("/coaching/appel")
    said = f"{cv.session_name(first)} {hm(first.minutes)}"
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert f'id="coach-call-session">{said}<' in r.text and f'data-sid="{first.id}"' in r.text
    assert re.findall(r'data-answer="(\w+)"', r.text) == ["go", "move"], "« On en parle » only with the chat"
    for name in re.findall(r"/static/audio/coach/(\w+)\.mp3\?v=([0-9a-f]+)", r.text):
        assert name[1] != "0" and (await c.get(f"/static/audio/coach/{name[0]}.mp3")).status_code == 200
    first.status = "done"
    await db_session.flush()
    r = await c.get("/coaching/appel")
    assert "coach-call-session" not in r.text and "data-answer" not in r.text and "repos.mp3" in r.text
    page = (await c.get("/coaching")).text
    assert "/static/js/coach-call.js" in page


async def test_nothing_once_done_missed_on_a_rest_day_or_with_seance_du_jour_off(client, people, db_session, clock,
                                                                                monkeypatch):
    athlete = people.athlete
    _, first = await _session_day(client, db_session, athlete, clock)
    _sent(monkeypatch)
    day = first.day
    first.status = "missed"  # « Pas faite »
    first.manual = True
    await db_session.flush()
    assert await rp.run(db_session, _at(day, 17, 34)) == 0
    first.status = "planned"
    assert nt.choose(athlete, nt.MORNING, nt.OFF)
    await db_session.flush()
    assert await rp.run(db_session, _at(day, 17, 34)) == 0, "« Jamais » stops them all"
    assert nt.choose(athlete, nt.MORNING, nt.MORNING_DEFAULT)
    planned = {r.day for r in await _rows(db_session, athlete) if r.status == "planned"}
    rest = next(day + timedelta(days=i) for i in range(1, 8) if day + timedelta(days=i) not in planned)
    clock.day = rest
    assert await rp.run(db_session, _at(rest, 17, 34)) == 0
    assert await _notes(db_session, athlete) == []


async def test_the_coach_rings_before_the_session_and_the_words_come_after(client, people, db_session, clock):
    """Owner, 2026-12-26: « Il faut avant les séances l'appel non ? »."""
    athlete = people.athlete
    plan, first = await _session_day(client, db_session, athlete, clock)
    first.slot_min, first.minutes = 18 * 60 + 30, 60  # 18:30 → 19:30
    zone = UTC

    def times(**kw):
        return [t.time() for t in rp.nudge_times(first, first.day, zone, **kw)]
    assert times() == [time(18, 0), time(20, 30)], "half an hour before, then an hour after it ends"
    first.slot_min = 7 * 60
    assert times() == [time(8, 0), time(17, 30)], "never before the night ends"
    first.slot_min = 12 * 60 + 15
    assert times() == [time(11, 45), time(17, 30)]
    first.slot_min = 20 * 60
    assert times() == [time(19, 30)], "an evening session: the call, nothing after it"
    first.slot_min = None
    assert times() == [time(17, 30), time(20, 0)]
    assert times(midday=True) == [time(11, 30), time(20, 0)]
    # who runs at lunch: the only moment they gave
    day = first.day
    assert await rp.run(db_session, _at(day, 11, 34)) == 0, "not known as a lunch runner"
    plan.moments = "midi"
    await db_session.flush()
    assert await rp.run(db_session, _at(day, 11, 34)) == 1
    assert await rp.run(db_session, _at(day, 17, 34)) == 0, "the call was made"
    assert await rp.run(db_session, _at(day, 20, 4)) == 1
    assert [n.path == "/coaching?appel=1" for n in await _notes(db_session, athlete)] == [True, False]


async def test_three_sessions_left_undone_one_goodbye_then_silence(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    plan, first = await _session_day(client, db_session, athlete, clock)
    _sent(monkeypatch)
    day = first.day
    for i in (2, 4, 6):
        await _past_session(db_session, plan, day - timedelta(days=i), status="missed")
    assert await rp.run(db_session, _at(day, 17, 34)) == 1
    assert await rp.run(db_session, _at(day, 20, 4)) == 0
    (only,) = await _notes(db_session, athlete)
    assert (only.title, only.body) == rp.GOODBYE and only.key == "relances-pause"
    only.sent_at = _at(day, 17, 35)
    await db_session.flush()
    nxt = next(r for r in await _rows(db_session, athlete) if r.status == "planned" and r.day > day)
    clock.day = nxt.day
    assert await rp.run(db_session, _at(nxt.day, 17, 34)) == 0, "silent while nothing is done"
    (await _past_session(db_session, plan, nxt.day - timedelta(days=1), status="done", manual=True))
    assert await rp.run(db_session, _at(nxt.day, 20, 4)) == 1, "a session done: the reminders are back"


async def test_a_race_is_said_a_week_before_the_eve_and_the_morning(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    sent = _sent(monkeypatch)
    await pr.register(db_session, athlete.id, TOKEN, "android")
    day = clock.day + timedelta(days=30)
    race = await _race(db_session, athlete, day, course=False, name="Trail des Crêtes")  # starts at 6:00
    for now, title in ((_at(day - timedelta(days=7), 18, 4), "J-7 : Trail des Crêtes 🏁"),
                       (_at(day - timedelta(days=1), 18, 4), "C’est demain : Trail des Crêtes 🎒"),
                       (_at(day, 4, 4), "C’est le grand jour 🔥 Trail des Crêtes")):
        assert await rp.run(db_session, now - timedelta(minutes=20)) == 0, "not before its hour"
        assert await rp.run(db_session, now) == 1
        assert await rp.run(db_session, now + timedelta(minutes=10)) == 0, "once"
        assert await nt.send_due(db_session, now + timedelta(minutes=1)) == 1, "the morning of a race is not held back"
        assert sent[-1]["title"] == title
    assert await rp.run(db_session, _at(day - timedelta(days=3), 18, 4)) == 0
    eve = (await _notes(db_session, athlete))[1]
    assert eve.body.startswith("Départ à 6\u202fh\u202f00. ") and eve.kind == "course" and not eve.mail
    assert eve.path == f"/simulator/routes/{race.id}" and pr.opened(eve.path) == eve.path
    assert "ouvrir=%2Fsimulator%2Froutes%2F" in sent[-1]["data"]["url"], "through /coaching for the installed apps"
    r = await _as(client, athlete).get("/coaching?ouvrir=" + eve.path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == eve.path


async def test_the_morning_of_the_plans_race_is_said_once(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    plan, first = await _session_day(client, db_session, athlete, clock)
    sent = _sent(monkeypatch)
    first.kind, first.structure = cp.RACE, cp.default_structure(cp.RACE, first.minutes)
    await db_session.flush()
    assert not rp._nagged(first), "nobody is asked at 17:30 whether the race is done"
    await _race(db_session, athlete, first.day, course=False)
    assert await pm.morning(db_session, plan, athlete, _at(first.day, 7, 34)) == 0
    assert sent == [] and plan.morning_push_on == first.day


async def test_the_call_rings_on_the_phones_whose_app_holds_the_ringtone(client, people, db_session, monkeypatch):
    """Owner, 2026-12-26: « Ok et pour l'appel coach ça n'a même pas sonnée »."""
    athlete = people.athlete
    sent = _sent(monkeypatch)
    old = "ExponentPushToken[oldoldoldold0123456789]"
    r = await _as(client, athlete).post("/coaching/push", json={"token": TOKEN, "platform": "android", "morning": True,
                                                               "ring": True})
    assert r.status_code == 200
    await pr.register(db_session, athlete.id, old, "android", morning=True)
    assert await pr.deliver(db_session, [TOKEN, old], "📞 Ton coach t’appelle", "Décroche.", "/coaching?appel=1") == 2
    by = {m["to"]: m for m in sent}
    assert (by[TOKEN]["sound"], by[TOKEN]["channelId"]) == ("coach_call.wav", "appel")
    assert by[old]["sound"] == "default" and "channelId" not in by[old], "an older app: a channel it lacks shows nothing"
    sent.clear()
    await pr.deliver(db_session, [TOKEN], "Séance du jour", "Footing", "/coaching")
    assert sent[0]["sound"] == "default" and "channelId" not in sent[0], "only the call rings"


async def test_the_coach_talks_only_with_the_accounts_named_and_so_many_times_a_day(client, people, db_session, clock,
                                                                                   monkeypatch):
    """Owner, 2026-12-26: « Et je n'ai pas pu discuter avec lui » ; the spoken call is paid by the minute."""
    from app.config import settings
    from app.services import coach_call

    athlete = people.athlete
    c = _as(client, athlete)
    _, first = await _session_day(client, db_session, athlete, clock)
    assert 'data-voice' not in (await c.get("/coaching/appel")).text
    assert (await c.post("/coaching/appel/voix")).status_code == 404, "nobody while no account is named"
    monkeypatch.setattr(settings, "COACH_VOICE_AGENT", "agent_test")
    assert (await c.post("/coaching/appel/voix")).status_code == 404
    monkeypatch.setattr(settings, "COACH_VOICE_USERS", f"someone@else.fr, {athlete.email.upper()}")
    counts: dict[str, int] = {}

    def count(key):
        counts[key] = counts.get(key, 0) + 1
        return counts[key]
    monkeypatch.setattr(coach_call, "_count", count)
    assert 'data-voice="' in (await c.get("/coaching/appel")).text
    r = await c.post("/coaching/appel/voix")
    said = f"{cv.session_name(first)} {hm(first.minutes)}"
    assert r.status_code == 200 and r.json() == {"agent": "agent_test", "seconds": 120, "seance": said,
                                                 "etat": "à faire aujourd’hui"}
    assert athlete.email not in r.text and (athlete.firstname or "x") not in r.text, "the session's name, nothing else"
    for _ in range(settings.COACH_VOICE_DAILY_PER_ATHLETE - 1):
        assert (await c.post("/coaching/appel/voix")).status_code == 200
    assert (await c.post("/coaching/appel/voix")).status_code == 429, "the athlete's calls of the day are spent"
    monkeypatch.setattr(coach_call, "_count", lambda key: None)
    assert (await c.post("/coaching/appel/voix")).status_code == 429, "no count kept: no call, it costs"
    r = await c.get("/auth/login")
    assert "wss://api.elevenlabs.io" in r.headers["content-security-policy"]
    for name in ("client.js", "rawAudioProcessor.js", "audioConcatProcessor.js", "libsamplerate.worklet.js"):
        assert (await c.get(f"/static/js/vendor/elevenlabs/{name}")).status_code == 200
