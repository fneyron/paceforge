"""Coaching › Classement entre amis (docs/classement.md): what counts as a session held, the ranking and the run of
weeks, a pair from its invitation to its end (the link, the people known, the answers), who sees what, the Coaching
line, the export, the migration."""
import importlib.util
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, inspect, select, text

from app.models.coaching import CoachingLink, CoachingPlan, CoachingSession
from app.models.friend import Friend, FriendLink
from app.models.notification import Notification
from app.models.user import User
from app.services import friends as fr
from tests.test_mobile import login

TODAY = date(2026, 12, 24)  # a Thursday
MONDAY = date(2026, 12, 21)


def row(day, status="planned", manual=False, ressenti=None, **more):
    return CoachingSession(plan_id=1, user_id=1, day=day, kind="footing", minutes=45, status=status, manual=manual,
                           ressenti=ressenti, **more)


def person(name, uid=1):
    return User(id=uid, email=f"{name}@x.fr", firstname=name.title(), lastname="Martin")


def test_a_session_counts_only_once_its_athlete_said_so():
    """A run matched by a watch or a connected service alone never counts: only « Fait » by hand or a ressenti."""
    assert not fr.said_done(row(MONDAY, "done", activity_id=5))  # matched, nothing said
    assert fr.said_done(row(MONDAY, "done", activity_id=5, ressenti=3))
    assert fr.said_done(row(MONDAY, "done", manual=True))
    assert not fr.said_done(row(MONDAY, "planned")) and not fr.said_done(row(MONDAY, "missed", manual=True))


def test_one_line_reads_the_week_and_the_run():
    rows = [row(MONDAY, "done", ressenti=2), row(MONDAY + timedelta(days=1), "done", activity_id=9),  # not said
            row(MONDAY + timedelta(days=2), "missed"), row(TODAY), row(MONDAY + timedelta(days=5)),
            row(MONDAY + timedelta(days=6), "cancelled")]
    # three weeks before: held (3/4), a pause (nothing), held (2/2), then a week missed
    rows += [row(MONDAY - timedelta(days=7 - i), "done", manual=True) for i in range(3)]
    rows += [row(MONDAY - timedelta(days=4))]
    rows += [row(MONDAY - timedelta(days=21 - i), "done", ressenti=4) for i in range(2)]
    rows += [row(MONDAY - timedelta(days=28)), row(MONDAY - timedelta(days=35), "done", manual=True)]
    line = fr.line_of(person("stella"), rows, TODAY, me=True)
    assert (line.planned, line.held) == (5, 1) and line.dots == ["held", "missed", "missed", "ahead", "ahead"]
    assert line.to_say == 1 and line.run == 2 and not line.complete
    assert line.name == "Stella M." and line.initials == "SM"
    # not shown to anyone else
    assert fr.line_of(person("stella"), rows, TODAY, me=False).to_say == 0


def test_the_ranking_is_the_share_held_never_the_volume():
    debutant = fr.line_of(person("deb", 1), [row(MONDAY + timedelta(days=i), "done", ressenti=3) for i in range(2)],
                          TODAY, False)
    ultra = fr.line_of(person("ultra", 2), [row(MONDAY + timedelta(days=i), "done", manual=True) for i in range(3)]
                       + [row(MONDAY + timedelta(days=5)), row(MONDAY + timedelta(days=6))], TODAY, False)
    pause = fr.line_of(person("pause", 3), [row(MONDAY, "cancelled")], TODAY, False)
    egal = fr.line_of(person("egal", 4), [row(MONDAY, "done", manual=True)], TODAY, False)
    ranked = fr.rank([ultra, pause, egal, debutant])
    assert [ln.name for ln in ranked] == ["Deb M.", "Egal M.", "Ultra M.", "Pause M."]
    assert [ln.rank for ln in ranked] == [1, 1, 3, None]  # 2/2 ties with 1/1, 3/5 comes after, a pause is not ranked
    assert debutant.complete and not ultra.complete
    assert fr.place_label(1) == "1er" and fr.place_label(3) == "3e"
    assert fr.week_label(TODAY) == "Semaine du 21 au 27 décembre"
    assert fr.week_label(date(2026, 12, 30)) == "Semaine du 28 décembre au 3 janvier"


def _csrf(html: str) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', html)[1]


async def _as(client, user, url="/coaching/amis"):
    client.cookies.clear()
    login(client, user)
    page = await client.get(url)
    return page, _csrf(page.text) if 'name="csrf_token"' in page.text else None


async def _plan(db, user, held: int, planned: int):
    today = datetime.now(timezone.utc).date()
    monday = fr.monday_of(today)
    plan = CoachingPlan(user_id=user.id, days="0,1,2,3,4,5,6", long_day=6, base_minutes=180, start_monday=monday,
                        generated_at=datetime.now(timezone.utc))
    db.add(plan)
    await db.flush()
    for i in range(planned):
        db.add(CoachingSession(plan_id=plan.id, user_id=user.id, day=monday, kind="footing", minutes=45 + i,
                               status="done" if i < held else "planned", manual=i < held))
    await db.flush()


async def test_a_pair_from_its_invitation_to_its_end(client, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    flo, stella, coach, autre = (User(email=f"{n}@x.fr", email_verified=True, firstname=n.title(), lastname="Martin")
                                 for n in ("flo", "stella", "coach", "autre"))
    db_session.add_all([flo, stella, coach, autre])
    await db_session.flush()
    db_session.add(CoachingLink(athlete_id=flo.id, coach_id=coach.id))
    await _plan(db_session, flo, 1, 4)
    await _plan(db_session, stella, 2, 2)
    await _plan(db_session, coach, 0, 3)

    # alone: inviting comes first, the link is theirs, the person they know is offered
    page, token = await _as(client, flo)
    assert page.status_code == 200 and 'id="fr-empty"' in page.text and 'id="fr-share"' in page.text
    link_row = await db_session.scalar(select(FriendLink).where(FriendLink.user_id == flo.id))
    link = f"/coaching/amis/invitation/{link_row.token}"
    assert link in page.text and "Coach M." in page.text and "Autre M." not in page.text
    assert (await client.post("/coaching/amis/inviter", data={"csrf_token": "bad", "user_id": str(coach.id)})).status_code == 403
    # someone not known cannot be asked by their number
    assert (await client.post("/coaching/amis/inviter",
                              data={"csrf_token": token, "user_id": str(autre.id)})).status_code == 400
    sent = await client.post("/coaching/amis/inviter", data={"csrf_token": token, "user_id": str(coach.id)})
    assert sent.status_code == 303 and sent.headers["location"] == "/coaching/amis?invites=1"
    told = (await db_session.scalars(select(Notification).where(Notification.user_id == coach.id))).all()
    assert [n.path for n in told] == ["/coaching/amis"] and "Flo M. t’invite" in told[0].body
    # not accepted yet: nobody sees anybody
    page = await client.get("/coaching/amis")
    assert 'id="fr-waiting"' in page.text and f'id="fr-row-{coach.id}"' not in page.text
    assert (await client.post(f"/coaching/amis/{coach.id}/bravo", data={"csrf_token": token})).status_code == 404

    # the link: signed out, who invites and nothing else; kept through the sign-in
    client.cookies.clear()
    out = await client.get(link)
    assert out.status_code == 200 and "Flo M." in out.text and "Se connecter" in out.text
    assert "pf_friend_invite" in out.headers.get("set-cookie", "") and "/auth/login?next=ami" in out.text
    assert (await client.get("/coaching/amis/invitation/inconnu")).status_code == 404
    # the installed apps open a friend's link through the event link's address
    via_app = await client.get(f"/coaching/evenements/invitation/{link_row.token}")
    assert via_app.status_code == 303 and via_app.headers["location"] == link
    client.cookies.clear()
    login(client, stella)
    client.cookies.set("pf_friend_invite", link_row.token, path="/coaching/amis")
    back = await client.get("/coaching/amis/invitation")
    assert back.status_code == 303 and back.headers["location"] == link
    page = await client.get(link)
    assert page.status_code == 200 and "Acceptes-tu que Flo M." in page.text and 'id="fr-join"' in page.text
    assert await fr.pair(db_session, flo.id, stella.id) is None  # opening the link agrees to nothing
    joined = await client.post(link, data={"csrf_token": _csrf(page.text)})
    assert joined.status_code == 303 and joined.headers["location"] == "/coaching/amis?bienvenue=1"
    assert (await fr.pair(db_session, flo.id, stella.id)).accepted_at is not None
    assert (await client.get(link)).status_code == 303  # already friends: the ranking

    # the ranking: Stella (2/2) before Flo (1/4); each sees the other's dots, no session name, no duration
    page = await client.get("/coaching/amis")
    order = re.findall(r'id="fr-row-(\d+)"', page.text)
    assert order == [str(stella.id), str(flo.id)] and "Flo M." in page.text and ">Toi<" in page.text
    board = re.search(r'<ol class="pf-fr-board".*?</ol>', page.text, re.S)[0]
    assert board.count('class="is-held"') == 3 and board.count('class="is-ahead"') + board.count('class="is-missed"') == 3
    assert "Footing" not in page.text and "45" not in board and " min" not in board
    assert f'id="fr-row-{coach.id}"' not in page.text and f'id="fr-row-{autre.id}"' not in page.text
    token = _csrf(page.text)
    cheered = await client.post(f"/coaching/amis/{flo.id}/bravo", data={"csrf_token": token})
    assert cheered.headers["location"] == "/coaching/amis?bravo=1"
    again = await client.post(f"/coaching/amis/{flo.id}/bravo", data={"csrf_token": token})
    assert again.headers["location"] == "/coaching/amis?bravo=0"  # once a day from the same person
    bravos = (await db_session.scalars(select(Notification).where(Notification.key == f"bravo:{stella.id}"))).all()
    assert len(bravos) == 1 and bravos[0].user_id == flo.id and "Stella M. t’encourage" in bravos[0].title

    # the coach accepts on the page; Coaching says the place in one line
    page, token = await _as(client, coach)
    assert f'id="fr-asked-{flo.id}"' in page.text
    asked_row = await fr.pair(db_session, flo.id, coach.id)
    assert (await client.post(f"/coaching/amis/demandes/{asked_row.id + 99}/accepter",
                              data={"csrf_token": token})).status_code == 400
    assert (await client.post(f"/coaching/amis/demandes/{asked_row.id}/accepter",
                              data={"csrf_token": token})).status_code == 303
    today = datetime.now(timezone.utc).date()
    assert [ln.name for ln in await fr.board(db_session, flo, today)] == ["Stella M.", "Flo M.", "Coach M."]
    summary = await fr.summary(db_session, flo, today)
    assert summary["label"] == "2e" and summary["of"] == 3 and (summary["held"], summary["planned"]) == (1, 4)
    assert await fr.summary(db_session, autre, today) is None
    # Stella and the coach are not friends with each other
    assert [ln.name for ln in await fr.board(db_session, stella, today)] == ["Stella M.", "Flo M."]

    # the export: the other's first name, never their week
    assert await fr.export(db_session, stella.id) == [
        {"avec": "Flo M.", "invite_par_moi": False, "depuis": (await fr.pair(db_session, flo.id, stella.id)).accepted_at.isoformat(),
         "en_attente": False}]

    # « Retirer » ends it for both; « Quitter » takes every pair and the link
    page, token = await _as(client, flo)
    assert (await client.post(f"/coaching/amis/{coach.id}/retirer", data={"csrf_token": token})).status_code == 303
    assert await fr.pair(db_session, flo.id, coach.id) is None
    assert (await client.post("/coaching/amis/quitter", data={"csrf_token": token})).status_code == 303
    assert not (await db_session.scalars(select(Friend))).all()
    assert await db_session.scalar(select(FriendLink).where(FriendLink.user_id == flo.id)) is None
    assert (await client.get(link)).status_code == 404  # the old link leads nowhere


def test_migration_roundtrip(tmp_path):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    spec = importlib.util.spec_from_file_location('friends_migration',
                                                  Path('alembic/versions/e3a5c7d9f1b2_friends.py'))
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine('sqlite:///' + str(tmp_path / 'friends.db'))
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY)'))
        conn.execute(text('INSERT INTO users VALUES (7), (8)'))
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()
        assert {'friends', 'friend_links'} <= set(inspect(conn).get_table_names())
        conn.execute(text("INSERT INTO friends (user_id,friend_id) VALUES (7,8)"))
        conn.execute(text("INSERT INTO friend_links (user_id,token,token_hash) VALUES (7,'t','h')"))
        migration.downgrade()
        assert not {'friends', 'friend_links'} & set(inspect(conn).get_table_names())
        assert conn.execute(text('SELECT count(*) FROM users')).scalar() == 2
    engine.dispose()
