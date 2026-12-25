"""Coaching › Événements (docs/evenements.md): the form's bounds, an event from its making to its deletion (the link,
the answers, the places, the invitations, the roles), who sees what, the Coaching calendar, the export, the
migration."""
import importlib.util
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, select, text
from starlette.datastructures import FormData

from app.models.coaching import CoachingLink
from app.models.event import Event, EventMember
from app.models.user import User
from app.services import events as ev
from tests.test_mobile import login

TODAY = date(2026, 12, 20)


def form(**more):
    values = {"kind": "sortie", "title": "Sortie longue", "starts_on": (TODAY + timedelta(days=6)).isoformat(),
              "start_time": "9:00", "place": "Parking du lac", "distance_km": "21,5", "climb_m": "350",
              "pace": "5:30/km", "capacity": "", "details": "Café après", "route_id": ""}
    values.update(more)
    return FormData(list(values.items()))


def test_the_form_bounds_every_value():
    values = ev.parse(form(), TODAY)
    assert values["start_min"] == 540 and values["distance_km"] == 21.5 and values["climb_m"] == 350
    assert values["ends_on"] is None and values["capacity"] is None
    stay = ev.parse(form(kind="stage", ends_on=(TODAY + timedelta(days=9)).isoformat()), TODAY)
    assert stay["ends_on"] == TODAY + timedelta(days=9)
    assert ev.parse(form(ends_on=(TODAY + timedelta(days=9)).isoformat()), TODAY)["ends_on"] is None  # a sortie
    assert ev.parse(form(start_time="18h30"), TODAY)["start_min"] == 18 * 60 + 30
    for bad in ({"title": "x"}, {"title": "x" * 81}, {"kind": "fete"}, {"starts_on": ""}, {"starts_on": "demain"},
                {"starts_on": (TODAY - timedelta(days=1)).isoformat()},
                {"starts_on": (TODAY + timedelta(days=800)).isoformat()}, {"start_time": "25:00"},
                {"distance_km": "NaN"}, {"distance_km": "-3"}, {"distance_km": "900"}, {"climb_m": "abc"},
                {"capacity": "1"}, {"details": "x" * 1001}, {"route_id": "12"},
                {"kind": "stage", "ends_on": (TODAY + timedelta(days=2)).isoformat()},
                {"kind": "stage", "ends_on": (TODAY + timedelta(days=40)).isoformat()}):
        with pytest.raises(ev.Invalid):
            ev.parse(form(**bad), TODAY)


def test_labels():
    e = Event(kind="stage", title="Stage", starts_on=date(2027, 4, 5), ends_on=date(2027, 4, 10), start_min=None)
    assert ev.when_label(e, TODAY) == "du lundi 5 au samedi 10 avril 2027"
    e = Event(kind="sortie", title="S", starts_on=date(2026, 12, 27), ends_on=None, start_min=9 * 60)
    assert ev.when_label(e, TODAY).startswith("dimanche 27 décembre · 9")
    assert ev.person(User(firstname="Florent", lastname="neyron")) == "Florent N."
    assert ev.person(User(firstname=None)) == "Sans prénom"


def _csrf(html: str) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', html)[1]


async def _as(client, user, url="/coaching/evenements"):
    client.cookies.clear()
    login(client, user)
    page = await client.get(url)
    return page, _csrf(page.text) if 'name="csrf_token"' in page.text else None


async def test_an_event_from_its_making_to_its_deletion(client, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    org, ami, coach, autre = (User(email=f"{n}@x.fr", email_verified=True, firstname=n.title(), lastname="Martin")
                              for n in ("org", "ami", "coach", "autre"))
    db_session.add_all([org, ami, coach, autre])
    await db_session.flush()
    db_session.add(CoachingLink(athlete_id=org.id, coach_id=coach.id))
    await db_session.flush()

    page, token = await _as(client, org, "/coaching/evenements/nouveau")
    assert page.status_code == 200 and "Nouvel événement" in page.text
    day = (datetime.now(timezone.utc).date() + timedelta(days=6)).isoformat()
    data = {"csrf_token": token, "kind": "sortie", "title": "<b>Sortie</b> du lac", "starts_on": day,
            "start_time": "09:00", "place": "Parking", "capacity": "2"}
    assert (await client.post("/coaching/evenements", data={**data, "csrf_token": "bad"})).status_code == 403
    bad = await client.post("/coaching/evenements", data={**data, "title": "x"})
    assert bad.status_code == 400 and "deux caractères" in bad.text and 'value="Parking"' in bad.text
    made = await client.post("/coaching/evenements", data=data)
    assert made.status_code == 303
    event = await db_session.scalar(select(Event))
    assert made.headers["location"] == f"/coaching/evenements/{event.id}?nouveau=1"
    page = await client.get(f"/coaching/evenements/{event.id}")
    assert page.status_code == 200 and "&lt;b&gt;Sortie" in page.text and 'id="ev-share"' in page.text
    assert event.invite_token and f"/coaching/evenements/invitation/{event.invite_token}" in page.text
    assert "Coach M." in page.text  # someone they know, offered to « Inviter »

    # someone outside sees nothing, whatever the number
    page, other = await _as(client, autre)
    assert (await client.get(f"/coaching/evenements/{event.id}")).status_code == 404
    assert (await client.post(f"/coaching/evenements/{event.id}/reponse",
                              data={"csrf_token": other, "answer": "oui"})).status_code == 404
    assert (await client.post(f"/coaching/evenements/{event.id}/inviter",
                              data={"csrf_token": other, "user_id": str(autre.id)})).status_code == 404

    # the link: signed out, the name and the day only, and the link kept through the sign-in
    client.cookies.clear()
    link = f"/coaching/evenements/invitation/{event.invite_token}"
    out = await client.get(link)
    assert out.status_code == 200 and "Se connecter" in out.text and "Parking" not in out.text
    assert "pf_event_invite" in out.headers.get("set-cookie", "")
    assert (await client.get("/coaching/evenements/invitation/inconnu")).status_code == 404
    client.cookies.clear()
    login(client, ami)
    client.cookies.set("pf_event_invite", event.invite_token, path="/coaching/evenements")
    back = await client.get("/coaching/evenements/invitation")
    assert back.status_code == 303 and back.headers["location"] == link
    page = await client.get(link)
    assert page.status_code == 200 and "Organisé par Org M." in page.text and "Parking" in page.text
    joined = await client.post(link, data={"csrf_token": _csrf(page.text), "answer": "oui"})
    assert joined.status_code == 303 and joined.headers["location"] == f"/coaching/evenements/{event.id}"
    member = await ev.member_of(db_session, event.id, ami.id)
    assert member.answer == "oui" and member.role == ev.PARTICIPANT
    page = await client.get(f"/coaching/evenements/{event.id}")
    assert "Viennent · 2 / 2" in page.text and 'id="ev-share"' not in page.text  # a participant: no link
    assert (await client.get(link)).status_code == 303  # already on the list: its page

    # the organiser invites the coach; the places are taken
    page, token = await _as(client, org, f"/coaching/evenements/{event.id}")
    assert (await client.post(f"/coaching/evenements/{event.id}/inviter",
                              data={"csrf_token": token, "user_id": str(autre.id)})).status_code == 400
    assert (await client.post(f"/coaching/evenements/{event.id}/inviter",
                              data={"csrf_token": token, "user_id": str(coach.id)})).status_code == 303
    page, _ = await _as(client, coach)
    assert "Invitations" in page.text and "Sortie" in page.text
    token = _csrf((await client.get(f"/coaching/evenements/{event.id}")).text)
    assert await ev.pending(db_session, coach.id, datetime.now(timezone.utc).date()) == 1
    full = await client.post(f"/coaching/evenements/{event.id}/reponse", data={"csrf_token": token, "answer": "oui"})
    assert full.status_code == 400 and "Complet" in full.text
    assert (await client.post(f"/coaching/evenements/{event.id}/reponse",
                              data={"csrf_token": token, "answer": "peutetre"})).status_code == 303
    assert (await ev.member_of(db_session, event.id, coach.id)).answer == "peutetre"

    # roles: a co-organiser; the last organiser cannot simply go
    page, token = await _as(client, org, f"/coaching/evenements/{event.id}")
    mine = await ev.member_of(db_session, event.id, org.id)
    left = await client.post(f"/coaching/evenements/{event.id}/quitter", data={"csrf_token": token})
    assert left.status_code == 400 and "seul organisateur" in left.text
    assert (await client.post(f"/coaching/evenements/{event.id}/membres/{mine.id}/role",
                              data={"csrf_token": token, "role": "participant"})).status_code == 400
    assert (await client.post(f"/coaching/evenements/{event.id}/membres/{member.id}/role",
                              data={"csrf_token": token, "role": "organisateur"})).status_code == 303
    assert member.role == ev.ORGANISER
    page, token = await _as(client, ami, f"/coaching/evenements/{event.id}")
    assert 'id="ev-share"' in page.text and "Modifier" in page.text
    edit = await client.get(f"/coaching/evenements/{event.id}/modifier")
    assert edit.status_code == 200
    saved = await client.post(f"/coaching/evenements/{event.id}", data={
        **{k: v for k, v in ev.form_values(event).items()}, "csrf_token": token, "title": "Sortie du lac", "capacity": ""})
    assert saved.status_code == 303 and event.title == "Sortie du lac" and event.capacity is None
    old = event.invite_token
    assert (await client.post(f"/coaching/evenements/{event.id}/lien", data={"csrf_token": token})).status_code == 303
    assert event.invite_token != old and await ev.by_token(db_session, old) is None
    assert (await client.post(f"/coaching/evenements/{event.id}/annuler", data={"csrf_token": token})).status_code == 303
    assert event.cancelled_at is not None
    page, token = await _as(client, coach, f"/coaching/evenements/{event.id}")
    assert "Événement annulé" in page.text and 'id="ev-answer-oui"' not in page.text
    assert (await client.post(f"/coaching/evenements/{event.id}/annuler", data={"csrf_token": token})).status_code == 404
    assert (await client.post(f"/coaching/evenements/{event.id}/supprimer",
                              data={"csrf_token": token})).status_code == 404
    page, token = await _as(client, org, f"/coaching/evenements/{event.id}")
    assert (await client.post(f"/coaching/evenements/{event.id}/supprimer",
                              data={"csrf_token": token})).status_code == 303
    assert await db_session.scalar(select(Event)) is None
    assert await db_session.scalar(select(EventMember)) is None


async def test_the_calendar_and_the_export(db_session):
    me = User(email="me@x.fr", firstname="Me")
    db_session.add(me)
    await db_session.flush()
    now = datetime.now(timezone.utc)
    stay = await ev.create(db_session, me, ev.parse(form(kind="stage", title="Stage", starts_on="2026-12-26",
                                                         ends_on="2026-12-28"), TODAY), now)
    gone = await ev.create(db_session, me, ev.parse(form(title="Annulée"), TODAY), now)
    gone.cancelled_at = now
    days = await ev.for_calendar(db_session, me.id, date(2026, 12, 1), date(2026, 12, 31))
    assert sorted(days) == ["2026-12-26", "2026-12-27", "2026-12-28"]
    assert days["2026-12-26"][0]["time"] and days["2026-12-27"][0]["time"] is None
    assert days["2026-12-27"][0]["id"] == stay.id
    rows = await ev.export(db_session, me.id)
    assert {r["nom"] for r in rows} == {"Stage", "Annulée"} and rows[0]["mon_role"] == "organisateur"
    assert all("membres" not in r for r in rows)
    assert [line.event.id for line in await ev.next_ones(db_session, me.id, TODAY)] == [stay.id]


async def test_the_coaching_page_shows_the_events(client, db_session, monkeypatch):
    from tests.test_coaching import _as as coach_as
    from tests.test_coaching import _plan

    monkeypatch.setattr(db_session, "commit", db_session.flush)
    me = User(email="cal@x.fr", email_verified=True, firstname="Cal", timezone="UTC")
    db_session.add(me)
    await db_session.flush()
    await _plan(client, db_session, me)
    today = datetime.now(timezone.utc).date()
    day = today + timedelta(days=2)
    await ev.create(db_session, me, ev.parse(form(title="Footing du club", starts_on=day.isoformat()), today),
                    datetime.now(timezone.utc))
    page = await coach_as(client, me).get(f"/coaching?jour={day.isoformat()}")
    assert page.status_code == 200
    # the plan counts it: one block, the session under the event's name (owner, 25 Dec 2026: « C’est quoi la sortie 1h ? »)
    assert 'class="pf-cal-event' not in page.text and re.search(r'is-event"[^>]*>\s*<span class="pf-cal-line"><b class="pf-cal-word">Footing du club', page.text)
    # on the road too: a dot on its week's bar, named in the bar's label, and one line under it (owner, 25 Dec 2026:
    # « Comment voir facilement les événements objectifs etc sans surcharger »); the card is for invitations only
    assert 'id="coach-events-all"' not in page.text and 'href="/coaching/evenements/' in page.text
    up = re.search(r'<a class="pf-cal-upnext is-event" id="coach-upnext" href="/coaching/evenements/\d+">.*?</a>', page.text, re.S)[0]
    assert "Footing du club" in up and "J-2" in up
    bars = re.findall(r'<a class="pf-cal-bar[^>]*aria-label="([^"]*)"[^>]*>(.*?)</a>', page.text, re.S)
    assert [("Footing du club" in label, "<u " in inner) for label, inner in bars].count((True, True)) == 1
    assert all(("Footing du club" in label) == ("<u " in inner) for label, inner in bars)


def test_migration_roundtrip(tmp_path):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    spec = importlib.util.spec_from_file_location('events_migration', Path('alembic/versions/p1e2v3e4n5t6_events.py'))
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine('sqlite:///' + str(tmp_path / 'events.db'))
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY)'))
        conn.execute(text('CREATE TABLE routes (id INTEGER PRIMARY KEY)'))
        conn.execute(text('INSERT INTO users VALUES (7)'))
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()
        assert {'events', 'event_members'} <= set(inspect(conn).get_table_names())
        conn.execute(text("INSERT INTO events (kind,title,starts_on) VALUES ('sortie','S','2026-12-27')"))
        conn.execute(text("INSERT INTO event_members (event_id,user_id,role) VALUES (1,7,'organisateur')"))
        migration.downgrade()
        assert not {'events', 'event_members'} & set(inspect(conn).get_table_names())
        assert conn.execute(text('SELECT id FROM users')).scalar() == 7
    engine.dispose()


async def test_an_account_deleted_leaves_its_events_an_organiser_or_takes_them_with_it(db_session):
    alone, org, ami = User(email="alone@x.fr"), User(email="org@x.fr"), User(email="ami@x.fr")
    db_session.add_all([alone, org, ami])
    await db_session.flush()
    now = datetime.now(timezone.utc)
    solo = await ev.create(db_session, alone, ev.parse(form(title="Seul"), TODAY), now)
    shared = await ev.create(db_session, org, ev.parse(form(title="À deux"), TODAY), now)
    await ev.join(db_session, shared, ami, now)
    solo_id, shared_id = solo.id, shared.id
    await ev.leave_all(db_session, alone.id)
    await ev.leave_all(db_session, org.id)
    await db_session.delete(org)
    await db_session.flush()
    assert await db_session.get(Event, solo_id) is None and await db_session.get(Event, shared_id) is not None
    assert (await ev.member_of(db_session, shared_id, ami.id)).role == ev.ORGANISER


def test_the_invitation_token_is_masked_in_the_logs():
    from app.log_redaction import redact
    line = '1.2.3.4 - "GET /coaching/evenements/invitation/ld3B8jrhBvPUWb4a1NBJ8UtA HTTP/1.1" 200'
    assert "ld3B8" not in redact(line) and "/coaching/evenements/invitation/*** HTTP" in redact(line)


async def test_coachings_plus_fills_in_the_day_open(client, db_session):
    """Coaching's « + » › « Un événement » (owner, 21 Dec 2026): the form opens on the day chosen in the calendar —
    a day to come only; a past or odd one leaves the date empty."""
    org = User(email="plus@x.fr", email_verified=True, firstname="Plus")
    db_session.add(org)
    await db_session.flush()
    day = (datetime.now(timezone.utc).date() + timedelta(days=4)).isoformat()
    page, _ = await _as(client, org, f"/coaching/evenements/nouveau?jour={day}")
    assert page.status_code == 200 and f'name="starts_on" required value="{day}"' in page.text
    assert 'value="sortie" checked' in page.text or 'value="sortie" selected' in page.text
    for odd in ("2020-01-01", "demain"):
        page, _ = await _as(client, org, f"/coaching/evenements/nouveau?jour={odd}")
        assert page.status_code == 200 and 'name="starts_on" required value=""' in page.text


async def test_several_people_invited_at_once_and_a_full_event_by_its_link(client, db_session):
    """Owner, 25 Dec 2026: « Fait une passe sur la gestion des événements comment on invite des gens ». People picked
    together, all or none; « Complet » by the link says so (it answered a server error) and lists nobody."""
    from app.models.notification import Notification

    org, a, b, c = (User(email=f"{n}@x.fr", email_verified=True, firstname=n.title(), lastname="Martin")
                    for n in ("org", "ana", "bob", "cyr"))
    db_session.add_all([org, a, b, c])
    await db_session.flush()
    db_session.add_all([CoachingLink(athlete_id=org.id, coach_id=a.id), CoachingLink(athlete_id=b.id, coach_id=org.id)])
    now = datetime.now(timezone.utc)
    day = now.date() + timedelta(days=6)
    event = await ev.create(db_session, org, ev.parse(form(starts_on=day.isoformat(), capacity="2"), now.date()), now)
    await db_session.commit()
    ids, url, token_url = [a.id, b.id, c.id], f"/coaching/evenements/{event.id}", event.invite_token
    page, token = await _as(client, org, url)
    assert page.text.index('id="inviter"') < page.text.index('id="membres"')
    assert 'data-share-text="Sortie longue, ' in page.text and "Tu viens ?" in page.text
    for bad in ([], [ids[0], ids[2]]):  # nobody; one of them not known
        r = await client.post(url + "/inviter", data={"csrf_token": token, "user_id": [str(i) for i in bad]})
        assert r.status_code == 400
    assert await ev.member_of(db_session, event.id, ids[0]) is None
    r = await client.post(url + "/inviter", data={"csrf_token": token, "user_id": [str(i) for i in ids[:2]]})
    assert r.status_code == 303 and r.headers["location"] == f"{url}?invites=2"
    assert "2 invitations envoyées." in (await client.get(r.headers["location"])).text
    told = (await db_session.scalars(select(Notification).order_by(Notification.user_id))).all()
    assert [(n.user_id, n.key, n.mail) for n in told] == [(i, f"invitation:{event.id}", True) for i in ids[:2]]

    _, token = await _as(client, a, url)
    assert (await client.post(url + "/reponse", data={"csrf_token": token, "answer": "oui"})).status_code == 303
    link = f"/coaching/evenements/invitation/{token_url}"
    _, token = await _as(client, c, link)
    full = await client.post(link, data={"csrf_token": token, "answer": "oui"})
    assert full.status_code == 400 and "Complet" in full.text and "Sortie longue" in full.text
    assert await ev.member_of(db_session, event.id, ids[2]) is None
    assert (await client.post(link, data={"csrf_token": token, "answer": "peutetre"})).status_code == 303

    client.cookies.clear()
    out = (await client.get(link)).text  # what a message shows of the link, and the app's own way in
    assert re.search(r'og:title" content="Sortie longue · ', out) and "Parking" not in out
    assert f'href="paceforge://evenement/{token_url}" hidden' in out
