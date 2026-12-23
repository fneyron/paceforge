"""Réglages › « Comment ton plan est écrit » (services/coaching_method): the plan first, and only its own rules."""
from sqlalchemy import select

from app.models.coaching import CoachingPlan
from app.services import coaching as co
from app.services import coaching_method as cm
from app.services import coaching_plan as cp
from tests.test_coaching import _as, _plan, beta, people  # noqa: F401


async def _method(db, athlete, **changes):
    plan = (await db.execute(select(CoachingPlan).where(CoachingPlan.user_id == athlete.id))).scalars().one()
    for key, value in changes.items():
        setattr(plan, key, value)
    await db.flush()
    return cm.method(await co.sync(db, plan, athlete), ai=False, shared=False)


def _said(how) -> str:
    return " ".join(line for _title, lines in how["topics"] for line in lines).replace("\u00a0", " ").replace("\u202f", " ")


async def test_only_this_plans_rules_are_said(client, people, beta, db_session, same_today):  # noqa: F811
    athlete = people.athlete
    _as(client, athlete)
    await _plan(client, db_session, athlete)
    how = await _method(db_session, athlete, intent=cp.PROGRESSER, level="regulier")
    assert sum(p["now"] for p in how["phases"]) == 1 and how["volume"]
    assert "10 % par semaine" in _said(how) and "Garder la forme" not in _said(how) and cm.BEGINNER not in _said(how)
    assert how["facts"][1][0] == "1 max" and "Ajustement par une IA" not in _said(how)
    held = await _method(db_session, athlete, intent=cp.ENTRETIEN)
    assert "le même volume chaque semaine" in _said(held) and "10 % par semaine" not in _said(held)
    ride = await _method(db_session, athlete, intent=cp.PROGRESSER, sport=cp.BIKE)
    assert "cible en watts" in _said(ride) and "allure" not in _said(ride)
    assert all(len(lines) <= 6 for _title, lines in how["topics"]), "short: a question, a few lines"
