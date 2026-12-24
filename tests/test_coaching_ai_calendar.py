"""The calendar and the plan adjusted by an AI (services/plan_ai, docs/coaching.md › « L’ajustement par une IA »,
« Les écrans »): an adjusted session says « ajustée » in its day, in the key and to a screen reader; the week says it
in its one sentence, opening the first adjusted day; the day shows what changed, why, and « Annuler cet ajustement »
after « Prévu », whose undo redraws the day with the session restored; « Prévu » prints the AI's target (its heart
rate never to a follower); the options and « Comment ça marche » name it only while it exists. With the feature off:
no trace at all. The person who follows the plan never reads a reason, the undo, nor the heart-rate target."""
import re

from sqlalchemy import select

from app.models.coaching import CoachingLink
from app.models.plan_ai import PlanAdjustment
from app.models.user import User
from app.services import plan_ai
from app.services import race_prep as rp
from app.services import plan_ai_client as pac
from tests.test_plan_ai import HTMX, NOW, FakeAI, _as, _free, _plan, _proposal, _ref, _rows, ai_on, athlete  # noqa: F401

REASON = "Tes 3 derniers footings étaient 8 bpm au-dessus de la cible : celui-ci passe à 30 min."
REASON_START = "Tes 3 derniers footings"


def _detail(page: str) -> str:
    return page.split('<section class="pf-cal-detail" id="jour"')[1].split("</section>\n    </div>")[0]


async def _adjusted(client, db, athlete, today, *, pace=None, hr=None):
    """One footing to come shortened to 30 min by the AI (with a target when asked); (plan, row, adjustment)."""
    plan = await _plan(client, db, athlete)
    athlete.plan_ai_consent_at = NOW
    row = await _free(db, athlete, today)
    ref = await _ref(db, plan, athlete, row)
    changes = [pac.Change(action="duration", ref=ref, minutes=30, reason=REASON)]
    if pace or hr:
        changes = [pac.Change(action="targets", ref=ref, pace_fast_s=pace[0] if pace else None,
                              pace_slow_s=pace[1] if pace else None, hr_low=hr[0] if hr else None,
                              hr_high=hr[1] if hr else None, reason=REASON)]
    call = await plan_ai.adjust(db, plan, athlete, ["activite"], NOW, ai=FakeAI(_proposal(*changes)))
    assert call.kept == 1, call.dropped
    adj = (await db.execute(select(PlanAdjustment))).scalar_one()
    return plan, row, adj


async def test_an_adjusted_day_does_not_say_it_and_its_undo_redraws_the_day(client, db_session, athlete, ai_on,
                                                                           same_today):
    """Owner, 17 Dec 2026 (« Met pas que c'est ajusté en fait on s'en fiche de cette information »): neither the cell
    nor the day says a session was adjusted; « Prévu » shows it as it is now."""
    plan, row, adj = await _adjusted(client, db_session, athlete, same_today)
    was = adj.before["minutes"]
    page = (await _as(client, athlete).get(f"/coaching?jour={row.day}")).text
    cell = re.search(rf'<a href="[^"]*" id="coach-w-{row.day}".*?</a>', page, re.S).group(0)
    assert "ajustée" not in cell and "changée par l’IA" not in page
    assert "coach-weekline-ai" not in page and "ajustée" not in page.split('id="coach-main"')[1]
    detail = _detail(page)
    assert REASON_START not in detail and plan_ai.UNDO not in detail and "pf-adjust" not in detail
    assert '<p class="pf-cal-one"><span>30 min</span>' in detail
    # undone from the day: the whole part comes back, « Prévu » with the session as it was
    r = await client.post(f"/coaching/ajustements/{adj.id}/annuler",
                          data={"jour": row.day.isoformat(), "calendrier": "1", "back": row.day.isoformat()},
                          headers=HTMX)
    assert r.status_code == 200 and 'id="coach-main"' in r.text and plan_ai.UNDONE in r.text
    detail = _detail(r.text)
    assert f'<p class="pf-cal-one"><span>{was} min</span>' in detail or f"Total {was} min" in detail
    assert "ajustée" not in r.text and "pf-adjust" not in detail
    # without JavaScript: back to the day
    assert plan is not None
    assert (await client.post(f"/coaching/ajustements/{adj.id}/annuler", data={"jour": row.day.isoformat()})
            ).headers["location"] == f"/coaching?jour={row.day}#jour"


async def test_the_ai_s_target_is_what_prevu_prints_and_never_its_heart_rate_to_a_follower(client, db_session,
                                                                                         athlete, ai_on,
                                                                                         same_today):
    _plan_, row, _adj = await _adjusted(client, db_session, athlete, same_today, hr=(120, 140))
    await db_session.refresh(row)
    cible = (row.structure or {}).get("cible") or {}
    assert cible.get("pace") or cible.get("hr"), row.structure
    detail = _detail((await _as(client, athlete).get(f"/coaching?jour={row.day}")).text)
    if cible.get("pace"):
        lo, hi = cible["pace"]
        assert f"{lo // 60}:{lo % 60:02d}⁠–⁠{hi // 60}:{hi % 60:02d} /km" in detail
    if cible.get("hr"):
        assert f"{cible['hr'][0]}⁠–⁠{cible['hr'][1]} bpm" in detail
    follower = User(email="suit@x.fr", email_verified=True, firstname="Paul", timezone="UTC")
    db_session.add(follower)
    await db_session.flush()
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=follower.id))
    await db_session.flush()
    theirs = (await _as(client, follower).get(f"/coaching/athletes/{athlete.id}?jour={row.day}")).text
    main = theirs.split('id="coach-main"')[1]
    for word in ("bpm", REASON_START, plan_ai.UNDO, "ajustée", "pf-adjust", "IA", "coaching/ajustements"):
        assert word not in main, word


async def test_the_options_and_the_method_name_it_only_while_it_exists(client, db_session, athlete, ai_on,
                                                                        same_today, monkeypatch):
    from app.config import settings

    await _plan(client, db_session, athlete)
    # « Modifier mon plan »: its switch among the plan's rows, and its line in the method
    page = (await _as(client, athlete).get("/coaching?refaire=1")).text
    group = page.split('id="entrainement"')[1].split('id="partage-plans"')[0]
    switch = re.search(r'<form method="post" action="/settings/plan-ai" class="pf-srow-form" id="plan-ia">.*?</form>',
                       group, re.S).group(0)
    assert "Ajustement par une IA" in switch and 'aria-checked="false"' in switch, "off by default"
    assert rp.fr(plan_ai.METHOD_LINE) in (await client.get("/coaching?refaire=1")).text
    athlete.plan_ai_consent_at = NOW
    assert 'role="switch" aria-checked="true"' in (await client.get("/coaching?refaire=1")).text.split('id="plan-ia"')[1]
    monkeypatch.setattr(settings, "PLAN_AI_ENABLED", False)
    page = (await client.get("/coaching?refaire=1")).text
    assert 'id="plan-ia"' not in page
    assert plan_ai.METHOD_LINE[:20] not in (await client.get("/coaching?refaire=1")).text


async def test_with_the_feature_off_no_trace_at_all(client, db_session, athlete, ai_on, same_today, monkeypatch):
    """An athlete who had adjustments, the feature switched off since: the calendar is the rules' calendar."""
    from app.config import settings

    _plan_, row, _adj = await _adjusted(client, db_session, athlete, same_today)
    monkeypatch.setattr(settings, "PLAN_AI_ENABLED", False)
    for url in (f"/coaching?jour={row.day}", f"/coaching?jour={row.day}&vue=mois", "/settings", "/coaching?refaire=1"):
        page = (await _as(client, athlete).get(url)).text
        main = page.split('id="main-content"')[1]
        words = re.sub(r"<(script|style)\b.*?</\1>", " ", main, flags=re.S)
        for trace in ("ajustée", "pf-adjust", "Annuler cet ajustement", "coaching/ajustements", "coach-opt-ai",
                      plan_ai.METHOD_LINE[:30]):
            assert trace not in words, (url, trace)
        assert not re.search(r"\bIA\b", re.sub(r"<[^>]+>", " ", words)), url


async def test_the_follower_never_reads_a_reason_the_undo_nor_the_week_s_ai_sentence(client, db_session, athlete,
                                                                                    ai_on, same_today):
    _plan_, row, _adj = await _adjusted(client, db_session, athlete, same_today)
    follower = User(email="suit2@x.fr", email_verified=True, firstname="Paul", timezone="UTC")
    db_session.add(follower)
    await db_session.flush()
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=follower.id))
    await db_session.flush()
    for url in (f"/coaching/athletes/{athlete.id}?jour={row.day}", f"/coaching/athletes/{athlete.id}?vue=mois"):
        main = (await _as(client, follower).get(url)).text.split('id="coach-main"')[1]
        for word in (REASON_START, "Pourquoi", plan_ai.UNDO, "ajustée", "automatiquement cette semaine",
                     "pf-adjust", "coaching/ajustements"):
            assert word not in main, (url, word)
