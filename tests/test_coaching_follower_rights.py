"""Coaching › what a person following the plan may do (owner, 20 Dec 2026: « est-ce que plusieurs personnes peuvent
regarder le plan de coaching de quelqu'un, le mettre à jour, créer des séances et le modifier ? », then « les
deux »: a read-only role for relatives, and the plan's settings for the coach).

The athlete chooses with the code (« Code pour un coach (peut modifier) » / « Code pour un proche (voit
seulement) ») and switches it per person at any time. A person who may change the plan adds, edits, moves, deletes
and comments sessions, and changes its answers (goal, days, volume, peak weeks) on « Modifier le plan de <Prénom> ».
A person who only looks sees every session and no action: each route that changes something answers 404. Every link
made before keeps what it gave (change)."""
import re
from datetime import timedelta

from sqlalchemy import select

from app.models.coaching import CoachingInvite, CoachingLink
from tests.test_coaching import HTMX, _as, _plan, _rows, people  # noqa: F401
from tests.test_coaching_start import _read


async def _code(client, athlete, droits: str | None) -> str:
    data = {"droits": droits} if droits else {}
    r = await _as(client, athlete).post("/coaching/share", data=data)
    assert r.status_code == 200  # Réglages, « Partager mon plan » open with the code, shown this once
    html = r.text
    assert "pf-coach-code" not in (await client.get("/coaching?refaire=1")).text
    return re.search(r'class="pf-coach-code"[^>]*>([A-Z0-9]{4}-[A-Z0-9]{4})<', html).group(1), html


async def test_a_link_made_before_and_a_code_by_default_may_change_the_plan(client, people, db_session, same_today):
    athlete, coach = people.athlete, people.coach
    await _plan(client, db_session, athlete)
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db_session.flush()
    link = (await db_session.execute(select(CoachingLink))).scalar_one()
    assert link.can_edit is True
    _code_, html = await _code(client, athlete, None)
    assert "La personne pourra modifier ton plan." in html
    assert (await db_session.execute(select(CoachingInvite.can_edit))).scalar_one() is True


async def test_a_relative_sees_the_plan_and_changes_nothing(client, people, db_session, same_today):
    athlete, coach = people.athlete, people.coach
    plan = await _plan(client, db_session, athlete)
    code, html = await _code(client, athlete, "voir")
    assert "La personne verra ton plan, sans le modifier." in html
    assert (await _as(client, coach).post("/coaching/athletes/join", data={"code": code})).status_code == 303
    link = (await db_session.execute(select(CoachingLink))).scalar_one()
    assert link.can_edit is False
    base = f"/coaching/athletes/{athlete.id}"
    upcoming = next(r for r in await _rows(db_session, athlete) if r.day > same_today)
    page = (await client.get(f"{base}?jour={upcoming.day}")).text
    assert "te montre son plan : tu le vois, sans le modifier." in page
    assert not re.search(r"\bcoachs?\b", _read(page), re.I), "the pages never say coach"
    for marker in ("/edit", "/delete", "/note", "&move=", "data-move=", 'id="coach-add"', "/reglages"):
        assert marker not in page.split('id="main-content"')[1], marker
    # every change answers 404, the plan untouched
    target = (same_today + timedelta(days=2)).isoformat()
    for path, data in ((f"{base}/sessions/{upcoming.id}/edit", {"kind": "footing", "minutes": "40"}),
                       (f"{base}/sessions/{upcoming.id}/move", {"to": target}),
                       (f"{base}/sessions/{upcoming.id}/note", {"note": "Allez"}),
                       (f"{base}/sessions/{upcoming.id}/delete", {}),
                       (f"{base}/sessions", {"day": target, "kind": "footing", "minutes": "30"}),
                       (f"{base}/plan", {"goal": "none", "days": ["1", "3"], "long_day": "3", "base": "120"})):
        assert (await client.post(path, data=data, headers=HTMX)).status_code == 404, path
    assert (await client.get(f"{base}/reglages")).status_code == 404
    assert (await client.get(f"{base}/calendar?jour={upcoming.day}&move={upcoming.id}", headers=HTMX)).status_code == 200
    await db_session.refresh(upcoming)
    await db_session.refresh(plan)
    assert (upcoming.origin, upcoming.pinned, upcoming.coach_comment) == ("auto", False, None)
    assert plan.days == "1,3,5,6"


async def test_the_athlete_switches_a_person_between_looking_and_changing(client, people, db_session, same_today):
    athlete, coach = people.athlete, people.coach
    await _plan(client, db_session, athlete)
    code, _ = await _code(client, athlete, "modifier")
    await _as(client, coach).post("/coaching/athletes/join", data={"code": code})
    base = f"/coaching/athletes/{athlete.id}"
    assert f'href="{base}/reglages"' in (await client.get(base)).text
    r = await _as(client, athlete).post(f"/coaching/coaches/{coach.id}/droits", data={"value": "off"})
    assert r.status_code == 303 and r.headers["location"] == "/coaching?refaire=1&outil=partage#partage"
    page = (await client.get(r.headers["location"])).text
    assert "Florent</b> suit ton plan" in page
    assert re.search(rf'id="coach-edit-{coach.id}"[^>]*aria-checked="false"', page)
    assert (await _as(client, coach).get(f"{base}/reglages")).status_code == 404, "at once"
    r = await _as(client, athlete).post(f"/coaching/coaches/{coach.id}/droits", data={"value": "on"})
    assert r.status_code == 303
    assert (await _as(client, coach).get(f"{base}/reglages")).status_code == 200
    # a new code typed by the same person changes nothing: the switch says what they may do
    code, _ = await _code(client, athlete, "voir")
    await _as(client, coach).post("/coaching/athletes/join", data={"code": code})
    assert (await db_session.execute(select(CoachingLink.can_edit))).scalar_one() is True
    # one button for the code, which only shows the plan
    page = (await _as(client, athlete).get("/coaching?refaire=1&outil=partage")).text
    assert page.count('name="droits"') == 1 and 'value="voir" id="coach-share-new"' in page and "Créer un code" in page
    # someone who does not follow the plan: 404
    assert (await _as(client, athlete).post(f"/coaching/coaches/{people.outsider.id}/droits",
                                            data={"value": "on"})).status_code == 404


async def test_the_coach_changes_the_plans_settings(client, people, db_session, same_today):
    athlete, coach = people.athlete, people.coach
    plan = await _plan(client, db_session, athlete)
    code, _ = await _code(client, athlete, "modifier")
    await _as(client, coach).post("/coaching/athletes/join", data={"code": code})
    base = f"/coaching/athletes/{athlete.id}"
    screen = await client.get(f"{base}/reglages")
    assert screen.status_code == 200
    assert f'action="{base}/plan"' in screen.text and f'hx-get="{base}/apercu"' in screen.text
    assert "Modifier le plan de Stella</h1>" in screen.text and "Enregistrer son plan" in screen.text
    for html in (screen.text, (await client.get(base)).text):
        assert not re.search(r"\bcoachs?\b", _read(html), re.I), "the pages never say coach"
    assert (await client.get(f"{base}/apercu?days=1&days=2&days=4&long_day=4&base=120", headers=HTMX)).status_code == 200
    r = await client.post(f"{base}/plan", data={"goal": "none", "days": ["0", "2", "4"], "long_day": "4",
                                                "base": "150"})
    assert r.status_code == 303 and r.headers["location"] == base
    await db_session.refresh(plan)
    assert (plan.days, plan.long_day, plan.base_minutes, plan.user_id) == ("0,2,4", 4, 150, athlete.id)
    # a refusal is said on the same screen, still the athlete's plan
    r = await client.post(f"{base}/plan", data={"goal": "none", "days": ["1"], "long_day": "1", "base": "150"})
    assert r.status_code == 200 and f'action="{base}/plan"' in r.text
    # the coach has no plan of their own: none was made
    from app.services import coaching as co
    assert await co.get_plan(db_session, coach.id) is None


SECOND_PERSON = re.compile(r"\b(tu|ta|tes|ton|toi|te)\b", re.I)


async def test_the_plans_screen_speaks_about_the_athlete_to_the_coach(client, people, db_session, same_today):
    """« Modifier le plan de <Prénom> » (owner, 21 Dec 2026): written to the athlete (« Ce que tu veux », « Ta
    première semaine », « Tu cours aujourd’hui »), it said « tu » to the person who changes the plan. Now every line
    is about the athlete: their name in place of « tu », « sa, ses, son » in place of « ta, tes, ton »."""
    athlete, coach = people.athlete, people.coach
    await _plan(client, db_session, athlete)
    code, _ = await _code(client, athlete, "modifier")
    await _as(client, coach).post("/coaching/athletes/join", data={"code": code})
    base = f"/coaching/athletes/{athlete.id}"
    screen = _read((await client.get(f"{base}/reglages")).text)
    assert "Ce que veut Stella" in screen and "Sa première semaine" in screen and "Stella court aujourd’hui" in screen
    assert not SECOND_PERSON.search(screen), SECOND_PERSON.search(screen)
    # the week drawn again, its peak line included
    part = (await client.get(f"{base}/apercu?intent=progresser&days=1&days=3&days=6&long_day=6&base=120",
                             headers=HTMX)).text
    part = " ".join([re.sub(r"<[^>]+>", " ", part), *re.findall(r'aria-label="([^"]*)"', part)])
    assert "semaines" in part and not SECOND_PERSON.search(part), part
    # a refusal, said on the same screen
    r = await client.post(f"{base}/plan", data={"intent": "course", "goal": "none", "days": ["1", "3", "6"],
                                                "long_day": "6", "base": "120"})
    refused = _read(r.text)
    assert "Choisis sa course" in refused and not SECOND_PERSON.search(refused), refused
    # the athlete's own screen still says « tu »
    own = _read((await _as(client, athlete).get("/coaching?refaire=1&objectif=1")).text)
    assert "Ce que tu veux" in own and "Ta première semaine" in own and "Tu cours aujourd’hui" in own
