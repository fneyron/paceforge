"""The plan adjusted by an AI, read by a person following the plan (owner, 8 Dec 2026; docs/coaching.md › « Ce que
voit la personne qui suit ton plan »): with the athlete's switch off, nothing of it (tests/test_coaching_ai_calendar);
on, the day's « ajustée » and each adjustment's « Pourquoi » — never « Annuler cet ajustement »,
which stays the athlete's own (the follower's write access is what it was)."""
from sqlalchemy import select

from app.models.coaching import CoachingLink
from app.models.plan_ai import PlanAdjustment
from app.models.user import User
from app.services import plan_ai
from tests.test_coaching_ai_calendar import REASON_START, _adjusted, _detail
from tests.test_plan_ai import HTMX, _as, ai_on, athlete  # noqa: F401


async def test_on_the_follower_reads_why_never_the_undo(client, db_session, athlete, ai_on, same_today):
    _plan, row, adj = await _adjusted(client, db_session, athlete, same_today, hr=(120, 140))
    follower = User(email="suit3@x.fr", email_verified=True, firstname="Paul", timezone="UTC")
    db_session.add(follower)
    await db_session.flush()
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=follower.id))
    await db_session.flush()
    url = f"/coaching/athletes/{athlete.id}?jour={row.day}"
    off = (await _as(client, follower).get(url)).text.split('id="coach-main"')[1]
    assert REASON_START not in off and "pf-adjust" not in off and "bpm" not in off
    r = await _as(client, athlete).post(f"/coaching/coaches/{follower.id}/sante", data={"value": "on"})
    assert r.status_code == 303
    page = (await _as(client, follower).get(url)).text
    detail = _detail(page)
    assert REASON_START in detail and "Pourquoi" in detail and "ajustée" in page
    assert "120\u2060–\u2060140\u202fbpm" in detail, "the heart-rate target in « Prévu »"
    assert plan_ai.UNDO not in page and "coaching/ajustements" not in page, "the undo stays the athlete's"
    month = (await client.get(f"/coaching/athletes/{athlete.id}?vue=mois")).text.split('id="coach-main"')[1]
    # the week counts no adjusted session for anyone (owner, 8 Dec 2026): the cell says « ajustée », the day says why
    assert "ajustée automatiquement." not in month and "ajustée" in month
    # the athlete's route, asked by the follower: their own (absent) adjustment, nothing undone
    r = await client.post(f"/coaching/ajustements/{adj.id}/annuler", data={"jour": row.day.isoformat()},
                          headers=HTMX)
    assert plan_ai.UNDO_GONE in r.text or r.status_code == 404
    kept = (await db_session.execute(select(PlanAdjustment).where(PlanAdjustment.id == adj.id))).scalar_one()
    assert kept.undone_at is None
