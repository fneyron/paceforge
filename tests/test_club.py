"""Coaching › « Mes séances club » (services/club, docs/coaching.md): said in « Discuter de mon plan », drawn before
anything changes, then the plan written around them by its own rules; taken back in one tap."""
from datetime import timedelta

from sqlalchemy import select

from app.models.activity import Activity
from app.services import club, plan_chat
from app.services import coaching as co
from app.services import coaching_plan as cp
from tests.test_plan_ai import HTMX, NOW, FakeAI, _as, _rows, _run, ai_on, athlete  # noqa: F401
from tests.test_plan_chat import URL, _ask, queued, talking  # noqa: F401


def _says(*sessions):
    return plan_chat.Answer(answer="C’est noté.", changes=[], club=[
        plan_chat.Club(date=d.isoformat(), minutes=m, hard=hard, text=text) for d, m, hard, text in sessions])


def _hard_pairs(rows):
    days = {r.day for r in rows if r.kind in cp.HARD and r.status == co.PLANNED}
    return [d for d in days if d + timedelta(days=1) in days]


async def _said(client, db, user, queued, *sessions):  # noqa: F811
    return await _ask(client, db, user, queued, "Voici mes séances club", FakeAI(_says(*sessions)))


async def test_a_club_timetable_is_drawn_then_the_plan_is_written_around_it(client, db_session, athlete, talking, queued):  # noqa: F811
    today = (await co.clock(db_session, athlete)).today
    monday = cp.monday_of(today) + timedelta(weeks=1)
    tuesdays = [monday + timedelta(days=1), monday + timedelta(days=8)]
    before = [(r.id, r.day, r.kind, r.minutes) for r in await _rows(db_session, athlete)]
    reply = await _said(client, db_session, athlete, queued, (tuesdays[0], 75, True, "6 × 1000 m"), (tuesdays[1], None, True, ""))
    assert [x["minutes"] for x in reply.proposal["club"]] == [75, club.USUAL]
    assert [(r.id, r.day, r.kind, r.minutes) for r in await _rows(db_session, athlete)] == before, "nothing before the tap"
    page = (await client.get(f"{URL}/fil", headers=HTMX)).text
    assert "2 séances club" in page and "6 × 1000 m" in page and page.count('class="pf-cw"') == 2

    drawn = reply.proposal["weeks"]
    assert "Appliqué" in (await client.post(f"{URL}/{reply.id}/appliquer", headers=HTMX)).text
    rows = [r for r in await _rows(db_session, athlete) if r.status == co.PLANNED]
    for week, day in zip(drawn, tuesdays, strict=True):
        mine = {r.day: r for r in rows if cp.monday_of(r.day) == cp.monday_of(day)}
        assert cp.is_club(mine[day].structure) and mine[day].kind == cp.QUALITY
        assert sum(r.kind in (cp.QUALITY, cp.HILLS) for r in mine.values()) == 1, "it takes the quality session's place"
        shown = {cp.monday_of(day) + timedelta(days=i): x for i, x in enumerate(week["after"]) if x}
        assert {d: [r.kind, r.minutes, cp.is_club(r.structure)] for d, r in mine.items()} == shown, "what was drawn"
    assert not [d for d in _hard_pairs(rows) if monday <= d < monday + timedelta(days=13)]
    again = [(r.id, r.day, r.kind) for r in await _rows(db_session, athlete)]
    await co.sync(db_session, talking, athlete)
    assert [(r.id, r.day, r.kind) for r in await _rows(db_session, athlete)] == again


async def test_today_s_club_session_takes_the_day_even_from_a_session_edited_by_hand(client, db_session, athlete, talking, queued):  # noqa: F811
    today = (await co.clock(db_session, athlete)).today
    row = co.add(db_session, talking, today, today, NOW, kind=cp.FOOTING, minutes=40,
                 origin="athlete")
    await db_session.flush()
    reply = await _said(client, db_session, athlete, queued, (today, 60, True, ""))
    await client.post(f"{URL}/{reply.id}/appliquer", headers=HTMX)
    there = [r for r in await _rows(db_session, athlete) if r.day == today and r.status == co.PLANNED]
    assert [cp.is_club(r.structure) for r in there] == [True] and there[0] is not row  # SQLite may give its id again

    # « Retirer »: the day goes back to the plan; no follower, no other session
    page = (await _as(client, athlete).get(f"/coaching?jour={today}")).text
    assert f'id="coach-club-{there[0].id}"' in page and "Séance club" in page
    assert (await client.post(f"/coaching/sessions/{there[0].id}/club", headers=HTMX)).status_code == 200
    assert not club.of(talking) and not any(cp.is_club(r.structure) for r in await _rows(db_session, athlete))


async def test_what_the_plan_cannot_hold_is_left_out(client, db_session, athlete, talking, queued):  # noqa: F811
    today = (await co.clock(db_session, athlete)).today
    reply = await _said(client, db_session, athlete, queued, (today - timedelta(days=1), 60, True, ""),
                        (today + timedelta(weeks=club.AHEAD_WEEKS, days=1), 60, True, ""))
    assert not reply.proposal
    ok = await _said(client, db_session, athlete, queued, (today + timedelta(days=3), 600, False, "x" * 200))
    assert ok.proposal["club"][0]["minutes"] == club.MINUTES[1] and len(ok.proposal["club"][0]["text"]) == club.TEXT_MAX


async def test_the_club_outlives_a_weekly_session_s_change(client, db_session, athlete, talking, queued):  # noqa: F811
    today = (await co.clock(db_session, athlete)).today
    reply = await _said(client, db_session, athlete, queued, (today + timedelta(days=4), 60, True, ""))
    await client.post(f"{URL}/{reply.id}/appliquer", headers=HTMX)
    talking.fixed = co.fixed_state((cp.Fixed(1, 60),), talking)
    assert len(club.of(talking)) == 1


async def test_a_session_done_offers_its_debrief(client, db_session, athlete, talking):  # noqa: F811
    row = next(r for r in await _rows(db_session, athlete) if r.status == co.PLANNED)
    planned = await plan_chat.about(db_session, athlete, row.id)
    assert "C’est ma séance club" in [w for _, w, _ in planned["asks"]]
    row.status = co.DONE
    done = await plan_chat.about(db_session, athlete, row.id)
    assert done["asks"][0][1] == "Fais le débrief" and "séance du" in done["asks"][0][2]


async def test_the_activity_s_page_opens_the_debrief(client, db_session, athlete, talking):  # noqa: F811
    today = (await co.clock(db_session, athlete)).today
    db_session.add(_run(athlete, today, 40, 1))
    await db_session.flush()
    run = (await db_session.execute(select(Activity))).scalar_one()
    await db_session.refresh(athlete)
    page = (await _as(client, athlete).get(f"/activity/{run.id}")).text
    href = page.split('id="chat-button" href="')[1].split('"')[0]
    assert "Fais le débrief" in (await client.get(href.replace("&amp;", "&"))).text
    outside = await plan_chat.about(db_session, athlete, None, run.id)
    assert outside["title"].startswith("Sortie hors plan") and await plan_chat.about(db_session, athlete, None, 10**6) is None
