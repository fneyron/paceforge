"""Notifications (owner, 2026-12-24: « Fait un tour complet des notifs […] ainsi que les notifs mails et il faut
pouvoir gérer les notifs »): the choices of Réglages, what is told to whom, once, when, by push and by mail."""
import re
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from app.models.event import Event, EventMember
from app.models.notification import Notification
from app.models.push import PushToken
from app.models.user import User
from app.services import email
from app.services import events as ev
from app.services import notifications as nt
from app.services import push_ressenti as pr
from tests.test_coaching import _as, _plan, _rows, people  # noqa: F401
from tests.test_coaching_goal import clock  # noqa: F401

TOKEN = "ExponentPushToken[abcdefghij0123456789]"
NOON = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


@pytest.fixture
def out(monkeypatch):
    """What left: the pushes and the mails."""
    class Out:
        pushes: list[dict] = []
        mails: list[tuple] = []
    o = Out()
    o.pushes, o.mails = [], []

    async def send(messages):
        o.pushes.extend(messages)
        return []
    monkeypatch.setattr(pr, "send", send)
    monkeypatch.setattr(email, "send_email",
                        lambda to, subject, html, text=None, headers=None: o.mails.append(
                            (to, subject, html, text, headers)) or True)
    return o


async def _user(db, name, **more) -> User:
    u = User(email=f"{name.lower()}@x.fr", firstname=name, lastname="Dupont", email_verified=True,
             timezone="Europe/Paris", **more)
    db.add(u)
    await db.flush()
    return u


async def _event(db, by, *people, day=date(2027, 1, 10), answers=None) -> Event:
    event = await ev.create(db, by, {"kind": "sortie", "title": "Sortie Sainte-Baume", "starts_on": day,
                                     "start_min": 540, "ends_on": None, "place": "Parking", "details": "",
                                     "distance_km": None, "climb_m": None, "pace": "", "capacity": None,
                                     "route_id": None}, NOON)
    for u, answer in zip(people, answers or [None] * len(people)):
        db.add(EventMember(event_id=event.id, user_id=u.id, role=ev.PARTICIPANT, answer=answer, created_at=NOON))
    await db.flush()
    return event


async def _rows_of(db) -> list[Notification]:
    return list((await db.scalars(select(Notification).order_by(Notification.id)
                                  .execution_options(populate_existing=True))).all())


# ── the choices ──

async def test_every_choice_is_in_settings_and_kept(client, people, db_session):
    me = people.athlete
    c = _as(client, me)
    page = (await c.get("/settings")).text
    assert 'id="notifications"' in page
    rows = re.findall(r'id="notif-(\w+)"', page[page.index('id="notifications"'):page.index('id="donnees"')])
    assert rows == ["phone", "matin", "ressenti", "evenements"], "three choices, and the phone's own when it is off"
    for kind in nt.SWITCHES:
        r = await c.post("/settings/notifications", data={"kind": kind, "value": "off"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/settings#notifications"
    r = await c.post("/settings/notifications", data={"kind": "matin", "value": "06:00"}, follow_redirects=False)
    assert r.status_code == 303
    await db_session.refresh(me)
    assert not any(nt.wants(me, k) for k in nt.SWITCHES) and nt.morning_at(me).hour == 6
    page = (await c.get("/settings")).text
    assert 'id="notif-mail"' in page, "the way back, once refused"
    assert not nt.wants(me, "plan") and nt.wants(me, "connexions")
    assert 'aria-checked="false"' in page and '<option value="06:00" selected>' in page
    for data in ({"kind": "matin", "value": "03:00"}, {"kind": "autre", "value": "off"}, {"kind": "mail", "value": "x"}):
        assert (await c.post("/settings/notifications", data=data, follow_redirects=False)).status_code == 422
    for kind in nt.SWITCHES:
        nt.choose(me, kind, "on")
    nt.choose(me, "matin", nt.MORNING_DEFAULT)
    assert me.notification_prefs is None, "the defaults are not stored"


async def test_the_phone_that_schedules_them_itself_reads_the_choices(client, people, db_session, clock):
    me = people.athlete
    await _plan(client, db_session, me)
    c = _as(client, me)
    body = (await c.get("/coaching/rappels")).json()
    assert body["at"] == "07:30" and any(not s["done"] for s in body["sessions"])
    nt.choose(me, "matin", "off")
    nt.choose(me, "ressenti", "off")
    await db_session.flush()
    body = (await c.get("/coaching/rappels")).json()
    assert body["at"] is None and all(s["done"] and s["felt"] for s in body["sessions"])


# ── a tap ──

def test_a_tap_opens_through_coaching_on_every_installed_app():
    """The installed apps open /coaching only: « C'était comment ? » named /activity/… and its tap did nothing."""
    for path in ("/activity/42#ressenti", "/coaching/evenements/7", "/settings?outil=partage#partage",
                 "/settings#official-polar"):
        url = urlsplit(pr.link(path))
        assert url.path == "/coaching" and not url.fragment
        assert pr.opened(parse_qs(url.query)["ouvrir"][0]) == path
    assert urlsplit(pr.link("/coaching?d=2026-12-24")).query == "d=2026-12-24"
    for bad in ("https://evil.test/", "//evil.test", "/\\evil.test", "/auth/logout", "/activity/4/../..", "", None):
        assert pr.opened(bad) is None


async def test_the_page_a_tap_asks_for(client, people):
    c = _as(client, people.athlete)
    r = await c.get("/coaching", params={"ouvrir": "/activity/42#ressenti"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/activity/42#ressenti"
    r = await c.get("/coaching", params={"ouvrir": "//evil.test"}, follow_redirects=False)
    assert r.headers["location"] == "/coaching"


# ── sending ──

async def test_told_once_by_push_or_by_mail(db_session, monkeypatch, out):
    ann, bob, cat = [await _user(db_session, n) for n in ("Ann", "Bob", "Cat")]
    event = await _event(db_session, ann, bob, cat)
    await pr.register(db_session, bob.id, TOKEN, "ios")
    await nt.event_invited(db_session, event, ann, bob, NOON)
    await nt.event_invited(db_session, event, ann, bob, NOON)
    assert len(await _rows_of(db_session)) == 1
    assert await nt.send_due(db_session, NOON) == 1
    assert await nt.send_due(db_session, NOON) == 0
    assert out.mails == [], "the phone told: no second time by mail"
    await nt.event_invited(db_session, event, ann, cat, NOON)
    assert await nt.send_due(db_session, NOON) == 1
    push, mail = out.pushes[0], out.mails[0]
    assert len(out.pushes) == len(out.mails) == 1
    assert push["title"] == "Sortie Sainte-Baume"
    assert push["body"].startswith("Ann D. t’invite : dimanche 10 janvier") and push["body"].endswith("Tu viens ?")
    assert push["data"]["url"] == pr.link(f"/coaching/evenements/{event.id}")
    assert mail[0] == "cat@x.fr" and f"/coaching/evenements/{event.id}" in mail[2] and "Tu viens ?" in mail[3]
    assert mail[4]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    await nt.event_invited(db_session, event, ann, bob, NOON + timedelta(days=2))
    assert len(await _rows_of(db_session)) == 2, "never told twice"

    async def down(messages):
        raise RuntimeError("Expo is down")
    monkeypatch.setattr(pr, "send", down)
    await nt.event_cancelled(db_session, event, ann, NOON)
    assert await nt.send_due(db_session, NOON + timedelta(hours=1)) == 2
    assert [m[0] for m in out.mails[1:]] == ["bob@x.fr", "cat@x.fr"], "a push that cannot leave goes by mail"


async def test_a_choice_is_obeyed_until_the_last_moment(db_session, out):
    ann, bob = await _user(db_session, "Ann"), await _user(db_session, "Bob")
    event = await _event(db_session, ann, bob)
    await pr.register(db_session, bob.id, TOKEN, "ios")
    await nt.event_invited(db_session, event, ann, bob, NOON)
    nt.choose(bob, "mail", "off")
    await db_session.flush()
    await nt.send_due(db_session, NOON)
    assert len(out.pushes) == 1 and out.mails == []
    await nt.event_cancelled(db_session, event, ann, NOON)
    nt.choose(bob, "evenements", "off")
    await db_session.flush()
    assert await nt.send_due(db_session, NOON + timedelta(hours=1)) == 0
    await nt.event_cancelled(db_session, event, ann, NOON + timedelta(hours=2))
    assert await nt.send_due(db_session, NOON + timedelta(hours=3)) == 0
    assert len(out.pushes) == 1 and out.mails == []


async def test_an_address_not_confirmed_gets_no_mail(db_session, out):
    ann, bob = await _user(db_session, "Ann"), await _user(db_session, "Bob")
    bob.email_verified = False
    event = await _event(db_session, ann, bob)
    await nt.event_invited(db_session, event, ann, bob, NOON)
    await nt.send_due(db_session, NOON)
    assert out.mails == []


async def test_the_night_is_quiet_unless_it_is_tomorrow(db_session, out):
    ann, bob = await _user(db_session, "Ann"), await _user(db_session, "Bob")
    late = datetime(2026, 12, 24, 22, 30, tzinfo=UTC)  # 23:30 in Paris
    far, near = await _event(db_session, ann, bob), await _event(db_session, ann, bob, day=date(2026, 12, 25))
    await nt.event_invited(db_session, far, ann, bob, late)
    await nt.event_invited(db_session, near, ann, bob, late)
    a, b = await _rows_of(db_session)
    assert nt._utc(a.not_before) == datetime(2026, 12, 25, 7, 0, tzinfo=UTC), "8:00 in Paris"
    assert nt._utc(b.not_before) == late


async def test_old_news_is_let_go(db_session, out):
    ann, bob = await _user(db_session, "Ann"), await _user(db_session, "Bob")
    event = await _event(db_session, ann, bob)
    await nt.event_invited(db_session, event, ann, bob, NOON)
    assert await nt.send_due(db_session, NOON + timedelta(hours=30)) == 0
    assert out.mails == [] and (await _rows_of(db_session))[0].sent_at is not None
    await nt.forget_old(db_session, NOON + timedelta(days=200))
    assert await _rows_of(db_session) == []


async def test_one_failure_never_stops_the_others(db_session, monkeypatch, out):
    ann, bob, cat = [await _user(db_session, n) for n in ("Ann", "Bob", "Cat")]
    event = await _event(db_session, ann, bob, cat)
    for i, u in enumerate((bob, cat)):
        await pr.register(db_session, u.id, f"ExponentPushToken[abcdefghij{i}]", "ios")
        nt.choose(u, "mail", "off")
        await nt.event_invited(db_session, event, ann, u, NOON)
    await db_session.commit()
    seen = []

    async def send(messages):
        seen.append(messages)
        if len(seen) == 1:
            raise RuntimeError("Expo is down")
        return []
    monkeypatch.setattr(pr, "send", send)
    assert await nt.send_due(db_session, NOON) == 1
    assert len(seen) == 2


# ── the events ──

async def test_a_change_of_time_or_place_is_told_to_who_may_come(db_session, out):
    ann, bob, cat = [await _user(db_session, n) for n in ("Ann", "Bob", "Cat")]
    event = await _event(db_session, ann, bob, cat, answers=["oui", "non"])
    before = nt.where_when(event)
    event.details = "Prends de l’eau"
    await nt.event_changed(db_session, event, ann, before, NOON)
    assert await _rows_of(db_session) == [], "the details are no news"
    event.start_min = 600
    await nt.event_changed(db_session, event, ann, before, NOON)
    event.start_min = 630
    await nt.event_changed(db_session, event, ann, before, NOON)
    rows = await _rows_of(db_session)
    assert [r.user_id for r in rows] == [bob.id], "not the organiser who changed it, nor who does not come"
    assert ev.clock_time(630) in rows[0].body, "two changes in a row: the last one, once"


async def test_a_cancellation_undone_at_once_is_not_told(db_session, out):
    ann, bob = await _user(db_session, "Ann"), await _user(db_session, "Bob")
    event = await _event(db_session, ann, bob, answers=["oui"])
    await nt.event_cancelled(db_session, event, ann, NOON)
    await nt.event_restored(db_session, event, ann, NOON)
    assert await _rows_of(db_session) == []
    await nt.event_cancelled(db_session, event, ann, NOON)
    await nt.send_due(db_session, NOON + timedelta(minutes=3))
    await nt.event_restored(db_session, event, ann, NOON + timedelta(minutes=5))
    assert [r.title for r in await _rows_of(db_session)] == ["Sortie Sainte-Baume : annulé",
                                                             "Sortie Sainte-Baume : rétabli"]


async def test_the_evening_before_once_to_who_comes(db_session, out):
    ann, bob = await _user(db_session, "Ann"), await _user(db_session, "Bob")
    await _event(db_session, ann, bob, day=date(2026, 12, 25), answers=["peutetre"])
    assert await nt.event_eves(db_session, NOON) == 0, "not at noon"
    evening = datetime(2026, 12, 24, 17, 5, tzinfo=UTC)
    assert await nt.event_eves(db_session, evening) == 1
    assert await nt.event_eves(db_session, evening + timedelta(minutes=10)) == 0
    row = (await _rows_of(db_session))[0]
    assert row.user_id == ann.id and row.body.startswith("C’est demain à 9") and not row.mail


async def test_an_invitation_without_an_answer_is_said_once_more(db_session, out):
    ann, bob, cat, dan = [await _user(db_session, n) for n in ("Ann", "Bob", "Cat", "Dan")]
    event = await _event(db_session, ann, bob, cat, day=date(2026, 12, 27), answers=[None, "non"])
    evening = datetime(2026, 12, 24, 17, 5, tzinfo=UTC)
    assert await nt.event_eves(db_session, evening) == 0, "invited the same day: no reminder"
    for m, _ in await ev.members(db_session, event.id):
        m.created_at = NOON - timedelta(days=2)
    db_session.add(EventMember(event_id=event.id, user_id=dan.id, role=ev.PARTICIPANT, created_at=NOON))
    await db_session.flush()
    assert await nt.event_eves(db_session, evening) == 1
    assert await nt.event_eves(db_session, evening + timedelta(minutes=10)) == 0
    row = (await _rows_of(db_session))[0]
    assert row.user_id == bob.id and row.mail and row.body.startswith("C’est dans 3 jours : dimanche 27 décembre")


async def test_off_the_list_nothing_more_is_told_and_a_new_invitation_is(db_session, out):
    ann, bob = await _user(db_session, "Ann"), await _user(db_session, "Bob")
    event = await _event(db_session, ann, bob)
    await nt.event_invited(db_session, event, ann, bob, NOON)
    await nt.event_left(db_session, event.id, bob.id)
    assert await _rows_of(db_session) == [], "taken off before it was told"
    await nt.event_invited(db_session, event, ann, bob, NOON)
    await nt.send_due(db_session, NOON)
    await nt.event_left(db_session, event.id, bob.id)
    await nt.event_invited(db_session, event, ann, bob, NOON + timedelta(hours=1))
    assert await nt.send_due(db_session, NOON + timedelta(hours=1)) == 1 and len(out.mails) == 2


async def test_an_event_deleted_leaves_no_way_to_its_page(db_session, out):
    ann, bob = await _user(db_session, "Ann"), await _user(db_session, "Bob")
    event = await _event(db_session, ann, bob)
    await nt.event_invited(db_session, event, ann, bob, NOON)
    await nt.event_cancelled(db_session, event, ann, NOON, erased=True)
    assert [r.path for r in await _rows_of(db_session)] == ["/coaching/evenements"]


async def test_the_events_pages_tell(client, people, db_session):
    """Through the routes: invite, answer, edit, cancel, delete."""
    from tests.test_events import _as as at

    ann, bob = people.coach, people.athlete
    event = await _event(db_session, ann, bob, day=date.today() + timedelta(days=30))
    await db_session.commit()
    page = f"/coaching/evenements/{event.id}"
    _, token = await at(client, bob, page)
    r = await client.post(page + "/reponse", follow_redirects=False, data={"answer": "oui", "csrf_token": token})
    assert r.status_code == 303
    assert [(n.user_id, n.key) for n in await _rows_of(db_session)] == [(ann.id, f"reponse:{event.id}:{bob.id}:oui")]
    _, token = await at(client, ann, page)
    for action in ("annuler", "annuler", "supprimer"):
        r = await client.post(f"{page}/{action}", data={"csrf_token": token}, follow_redirects=False)
        assert r.status_code == 303
    last = (await _rows_of(db_session))[-1]
    assert last.user_id == bob.id and last.key == f"annule:{event.id}" and last.path == "/coaching/evenements"


# ── the plan shared ──

async def test_a_follower_joins_then_changes_the_plan(client, people, db_session, clock):
    from app.services import coaching as co

    athlete, coach = people.athlete, people.coach
    await _plan(client, db_session, athlete)
    code = await co.new_invite(db_session, athlete.id, datetime.now(UTC), can_edit=True)
    await db_session.commit()
    c = _as(client, coach)
    assert (await c.post("/coaching/athletes/join", data={"code": code}, follow_redirects=False)).status_code == 303
    rows = await _rows_of(db_session)
    assert [(r.user_id, r.mail) for r in rows] == [(athlete.id, True)] and "peut le modifier" in rows[0].body
    row = next(r for r in await _rows(db_session, athlete) if r.status == "planned" and r.day >= clock.day)
    for note in ("Doucement", "Très doucement"):
        await c.post(f"/coaching/athletes/{athlete.id}/sessions/{row.id}/note", data={"note": note})
    changed = [r for r in await _rows_of(db_session) if r.key == f"plan:{coach.id}"]
    assert len(changed) == 1 and changed[0].user_id == athlete.id
    await _as(client, athlete).post(f"/coaching/sessions/{row.id}/note", data={"note": "ok"})
    assert len(await _rows_of(db_session)) == 2, "one's own change is no news"


# ── a link to reconnect ──

async def test_a_lost_link_is_told_every_three_days_at_most(db_session, out):
    bob = await _user(db_session, "Bob")
    await nt.link_lost(db_session, bob.id, "polar", "Polar", official=True)
    await nt.link_lost(db_session, bob.id, "polar", "Polar", official=True)
    rows = await _rows_of(db_session)
    assert len(rows) == 1 and rows[0].path == "/settings#official-polar" and rows[0].mail
    await nt.link_back(db_session, bob.id, "polar")
    assert await _rows_of(db_session) == [], "reconnected before it was told"


# ── the mails ──

async def test_the_way_out_of_the_mails(client, db_session):
    bob = await _user(db_session, "Bob")
    await db_session.commit()
    url = nt.mail_off_url(bob.id)
    path = url[url.index("/notifications"):]
    r = await client.get(path)
    assert r.status_code == 200 and "Ne plus recevoir ces mails" in r.text
    await db_session.refresh(bob)
    assert nt.wants(bob, "mail"), "a scanner opening the link changes nothing"
    r = await client.post(path, content="List-Unsubscribe=One-Click",
                          headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 200 and "C’est noté" in r.text
    await db_session.refresh(bob)
    assert not nt.wants(bob, "mail") and nt.wants(bob, "evenements")
    assert (await client.get("/notifications/mail?token=1.abc")).status_code == 404
    assert (await client.post(path + "x")).status_code == 404


def test_a_mail_carries_its_text_and_escapes_names(monkeypatch):
    sent = []
    monkeypatch.setattr(email, "send_email", lambda *a, **k: sent.append((a, k)) or True)
    email.send_notification_email("a@b.fr", "Trail <b>&\nco", "Ann <script>", "https://x.fr/?a=1&b=2", "https://x.fr/off")
    (_to, subject, html), more = sent[0]
    assert "\n" not in subject and "<script>" not in html and "&lt;script&gt;" in html
    assert "Ann <script>" in more["text"] and more["headers"]["List-Unsubscribe"] == "<https://x.fr/off>"


async def test_a_new_password_is_told(client, db_session, monkeypatch):
    from app.services.auth import hash_token

    told = []
    monkeypatch.setattr("app.routers.auth.send_password_changed_email", told.append)
    bob = await _user(db_session, "Bob", password_reset_token=hash_token("jeton"),
                      password_reset_expires_at=datetime.now(UTC) + timedelta(hours=1))
    await db_session.commit()
    r = await client.post("/auth/reset-password", data={"token": "jeton", "password": "un-nouveau-mot"},
                          follow_redirects=False)
    assert r.status_code == 302 and told == [bob.email]


# ── what Apple and Google answered ──

async def test_the_receipts_forget_a_dead_phone_and_say_a_missing_key(db_session, monkeypatch, caplog):
    import httpx

    bob = await _user(db_session, "Bob")
    await pr.register(db_session, bob.id, TOKEN, "ios")

    def handler(request):
        return httpx.Response(200, json={"data": {
            "a": {"status": "error", "details": {"error": "DeviceNotRegistered"}},
            "b": {"status": "error", "details": {"error": "InvalidCredentials"}}, "c": {"status": "ok"}}})
    real = httpx.AsyncClient
    monkeypatch.setattr(pr.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler)))
    assert await pr.read_receipts(db_session, {"a": TOKEN, "b": "x", "c": "y"}) == 1
    assert (await db_session.scalars(select(PushToken))).all() == []
    assert "InvalidCredentials" in caplog.text
