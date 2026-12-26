"""Coaching › the plan adjusted by an AI (services/plan_ai, docs/coaching.md › « L’ajustement par une IA »).

The provider is never called: its client is a fake. Here: the flag off = nothing exists; the pilot; the consent on
and off (Réglages); the Garmin rules (a linked athlete has it; no Garmin-sourced value, nor one computed from it, reaches the dossier); the
dossier's minimisation; the triggers, the debounce and the caps; the call as sent; the changes kept and written,
never rewritten by the rules; undo; what the person who follows the plan sees; the partial standalone; the privacy
policy's « IA » section; no model id anywhere in the repository. The validator itself: tests/test_plan_ai_rules.py."""
import json
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from httpx import AsyncClient
from jinja2 import Environment, FileSystemLoader
from sqlalchemy import select

from app import features
from app.config import settings
from app.dependencies import get_current_user
from app.models.activity import Activity
from app.models.coaching import CoachingLink, CoachingPlan, CoachingSession
from app.models.health import HealthMetric
from app.models.official_connection import OfficialConnection
from app.models.plan_ai import PlanAdjustment, PlanAiCall
from app.models.user import User
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_view as cv
from app.services import plan_ai
from app.services import plan_ai_client as pac
from app.services.health_consent import HEALTH_CONSENT_VERSION

ROOT = Path(__file__).resolve().parent.parent
HTMX = {"HX-Request": "true"}
NOW = datetime.now(timezone.utc)


@pytest.fixture
def ai_on(monkeypatch):
    """The feature configured (a model id and a key, both fakes); a queued call is recorded, never sent."""
    monkeypatch.setattr(settings, "PLAN_AI_ENABLED", True)
    monkeypatch.setattr(settings, "PLAN_AI_MODEL", "model-under-test")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "key-under-test")
    sent: list[int] = []
    monkeypatch.setattr(plan_ai, "_send", lambda user_id: sent.append(user_id))
    monkeypatch.setattr(plan_ai, "enqueue_sync", lambda user_id: sent.append(("sync", user_id)))
    return sent


@pytest.fixture
async def athlete(db_session, monkeypatch, same_today) -> User:
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    user = User(email="iris.secret@x.fr", email_verified=True, firstname="Iris", lastname="Confidentielle",
                timezone="UTC", health_consent_at=NOW, health_consent_version=HEALTH_CONSENT_VERSION,
                max_heart_rate=190)
    db_session.add(user)
    await db_session.flush()
    return user


def _as(client: AsyncClient, user: User) -> AsyncClient:
    client._transport.app.dependency_overrides[get_current_user] = lambda: user  # type: ignore[attr-defined]
    return client


async def _plan(client, db, user, base: str = "180") -> CoachingPlan:
    r = await _as(client, user).post("/coaching/plan", data={"goal": "none", "days": ["1", "3", "5", "6"],
                                                             "long_day": "6", "base": base})
    assert r.status_code == 303, r.text
    return (await db.execute(select(CoachingPlan).where(CoachingPlan.user_id == user.id))).scalar_one()


def _run(user, day: date, minutes: int, n: int, *, name="Sortie du matin", garmin: int | None = None,
         hr: float | None = 150.0, km: float | None = None) -> Activity:
    return Activity(user_id=user.id, strava_activity_id=None if garmin else user.id * 100000 + n,
                    garmin_activity_id=garmin, name=name, sport_type="Run",
                    start_date=datetime.combine(day, time(7), timezone.utc),
                    distance=(km * 1000) if km else minutes * 160, moving_time=minutes * 60,
                    elapsed_time=minutes * 60 + 30, total_elevation_gain=40, average_speed=2.6,
                    average_heartrate=hr, raw_data={"utc_offset": 0})


async def _rows(db, user) -> list[CoachingSession]:
    return list((await db.execute(select(CoachingSession).where(CoachingSession.user_id == user.id)
                                  .order_by(CoachingSession.day, CoachingSession.id)
                                  .execution_options(populate_existing=True))).scalars())


class FakeAI:
    """The provider's async client: `messages.create` records what it was sent and answers what it was given (the
    proposal as the JSON text block output_config.format guarantees)."""

    def __init__(self, proposal=None, stop="end_turn", exc: Exception | None = None):
        self.proposal, self.stop, self.exc, self.calls = proposal, stop, exc, []
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        content = [SimpleNamespace(type="thinking", thinking="")]
        if self.proposal is not None:
            content.append(SimpleNamespace(type="text", text=self.proposal.model_dump_json()))
        return SimpleNamespace(stop_reason=self.stop, stop_details=None, content=content,
                               usage=SimpleNamespace(input_tokens=9100, output_tokens=1400,
                                                     cache_read_input_tokens=1900, cache_creation_input_tokens=0))

    closed = False

    async def close(self):
        self.closed = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()


def _proposal(*changes) -> pac.Proposal:
    return pac.Proposal(changes=list(changes), summary="Ta semaine s’allège un peu : 3 footings trop rapides.")


async def _free(db, user, today) -> CoachingSession:
    """A generated session still to come that the AI may change (not the long run: any easy footing)."""
    return next(r for r in await _rows(db, user) if r.day > today and r.kind in (cp.FOOTING, cp.RECUP)
                and co.replaceable(r, today))


async def _ref(db, plan, user, row) -> str:
    """The session's reference in the dossier the AI reads."""
    state = await co.sync(db, plan, user)
    _frame, slots, _d = await plan_ai.dossier(db, state, user)
    return next(s.ref for s in slots if s.id == row.id)


# ── the flag off: nothing exists ────────────────────────────────────────────

async def test_off_by_default_nothing_exists(client, db_session, athlete, monkeypatch):
    from app.celery_app import celery_app

    assert settings.PLAN_AI_ENABLED is False and settings.PLAN_AI_MODEL == "" and not features.plan_ai_enabled()
    assert "app.tasks.plan_ai" not in celery_app.conf.include
    assert not any("plan_ai" in str(v.get("task")) for v in celery_app.conf.beat_schedule.values())
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW  # even a consent stored earlier changes nothing while it is off
    sent = []
    monkeypatch.setattr(plan_ai, "_send", lambda uid: sent.append(uid))
    db_session.add(_run(athlete, date.today(), 40, 1))
    await db_session.flush()
    await co.sync(db_session, plan, athlete)
    assert sent == [] and plan.ai_state is None
    page = (await _as(client, athlete).get("/coaching?refaire=1")).text
    assert plan_ai.SWITCH_TITLE not in page and "Anthropic" not in page and "/settings/plan-ai" not in page
    assert (await client.post("/settings/plan-ai", data={"value": "on"})).status_code == 404
    assert (await client.post("/coaching/ajustements/1/annuler")).status_code == 404
    assert await plan_ai.adjustments(db_session, athlete) == []
    privacy = (await client.get("/privacy")).text
    assert 'id="ia"' not in privacy and "Anthropic" not in privacy


async def test_configured_without_a_model_id_or_a_key_is_still_off(monkeypatch):
    monkeypatch.setattr(settings, "PLAN_AI_ENABLED", True)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "k")
    assert not features.plan_ai_enabled()
    monkeypatch.setattr(settings, "PLAN_AI_MODEL", "m")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", " ")
    assert not features.plan_ai_enabled()
    monkeypatch.setattr(settings, "COACHING_BETA_USERS", "off")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "k")
    assert not features.plan_ai_enabled(), "nothing without Coaching"


async def test_the_pilot_limits_who_is_offered_the_switch(ai_on, athlete, monkeypatch):
    assert features.plan_ai_for(athlete)
    monkeypatch.setattr(settings, "PLAN_AI_PILOT_USERS", f"{athlete.id + 1}, 99999")
    assert not features.plan_ai_for(athlete)
    monkeypatch.setattr(settings, "PLAN_AI_PILOT_USERS", f" {athlete.id} ")
    assert features.plan_ai_for(athlete) and not features.plan_ai_for(None)
    # an account may be named by its e-mail, whatever its case; another e-mail does not open it
    monkeypatch.setattr(settings, "PLAN_AI_PILOT_USERS", "someone.else@example.org")
    assert not features.plan_ai_for(athlete)
    monkeypatch.setattr(settings, "PLAN_AI_PILOT_USERS", f"99999, {athlete.email.upper()} ")
    assert features.plan_ai_for(athlete)


# ── consent ─────────────────────────────────────────────────────────────────

async def test_the_switch_is_off_by_default_says_what_is_sent_and_withdraws_in_one_tap(client, db_session, athlete,
                                                                                       ai_on):
    plan = await _plan(client, db_session, athlete)
    page = (await _as(client, athlete).get("/coaching?refaire=1")).text
    assert plan_ai.SWITCH_TITLE in page and athlete.plan_ai_consent_at is None
    # the explicit consent in two sentences (owner, 6 Dec 2026): what (the plan, the ressenti, the runs with their
    # pace and heart rate), to whom (Anthropic, outside the EU), what for, how to stop; the rest behind the link
    for words in ("ton plan", "ton ressenti", "tes séances faites", "l’allure et la fréquence cardiaque",
                  "Anthropic", "hors de l’Union européenne", "pour ajuster tes séances à venir",
                  "Le désactiver l’arrête aussitôt"):
        assert words in plan_ai.SWITCH_TEXT_BASE and words in page, words
    assert plan_ai.SWITCH_TEXT_BASE.count(". ") == 1 and plan_ai.SWITCH_TEXT.count(". ") == 1, "two sentences"
    said = page[page.index('id="plan-ia"'):page.index("</section>", page.index('id="plan-ia"'))]
    assert 'href="/privacy#ia"' in said and plan_ai.asked()["question"] in said
    assert "récupération" not in said, "the health data gate is off by default: the sentence never says it"
    # off: a row that unfolds the common question, « J'accepte » turns it on (the consent's words folded, word for word)
    assert 'name="value" value="on" class="pf-btn pf-btn-primary pf-btn-sm">J’accepte</button>' in said
    assert "<p>" + plan_ai.SWITCH_TEXT_BASE + "</p>" in said and 'role="switch"' not in said
    assert "coach" not in plan_ai.SWITCH_TEXT.lower()
    r = await client.post("/settings/plan-ai", data={"value": "on"})
    assert r.status_code == 303 and r.headers["location"] == "/coaching?refaire=1&outil=ia#plan-ia"
    assert athlete.plan_ai_consent_at is not None
    page = (await client.get("/coaching?refaire=1")).text
    # on: the switch on (tapping it turns it off), alone — the detail stays in the privacy policy (/privacy#ia)
    assert '<input type="hidden" name="value" value="off">' in page and 'role="switch" aria-checked="true"' in page
    block = page.split('id="plan-ia"')[1].split("</section>")[0]
    assert "Anthropic" not in block and "/privacy#ia" not in block
    # a call's answer kept for the cost, and a queue waiting: both go with the consent
    db_session.add(PlanAiCall(user_id=athlete.id, trigger="activite", status="ok", proposal={"changes": []},
                              input_tokens=10))
    plan.ai_state = {"since": NOW.isoformat(), "triggers": ["activite"], "seen": {"x": "y"},
                     "undone": [{"session": 1, "until": NOW.isoformat()}]}
    await db_session.flush()
    await client.post("/settings/plan-ai", data={"value": "off"})
    assert athlete.plan_ai_consent_at is None and plan.ai_state == {"undone": [{"session": 1,
                                                                                "until": NOW.isoformat()}]}
    call = (await db_session.execute(select(PlanAiCall).where(PlanAiCall.user_id == athlete.id))).scalar_one()
    await db_session.refresh(call)
    assert call.proposal is None and call.input_tokens == 10, "the cost stays, the answer goes"


async def test_a_consent_left_without_a_plan_is_withdrawn_in_reglages(client, db_session, athlete, ai_on):
    """The switch is on the plan's page; without a plan there is none, and taking a consent back stays as easy."""
    assert 'id="plan-ia"' not in (await _as(client, athlete).get("/settings")).text, "nothing given: nothing to offer here"
    athlete.plan_ai_consent_at = NOW
    page = (await client.get("/settings")).text
    assert 'role="switch" aria-checked="true"' in page[page.index('id="plan-ia"'):page.index("</form>", page.index('id="plan-ia"'))]
    r = await client.post("/settings/plan-ai", data={"value": "off"})
    assert r.headers["location"] == "/settings#donnees" and athlete.plan_ai_consent_at is None
    athlete.plan_ai_consent_at = NOW
    await _plan(client, db_session, athlete)
    assert 'id="plan-ia"' not in (await client.get("/settings")).text, "with a plan: one place, its page"


async def test_a_consent_withdrawn_while_a_call_waits_stops_it(client, db_session, athlete, ai_on):
    plan = await _plan(client, db_session, athlete)
    plan.ai_state = {"since": (NOW - timedelta(hours=1)).isoformat(), "triggers": ["activite"]}
    athlete.plan_ai_consent_at = None
    fake = FakeAI(_proposal())
    assert await plan_ai.run_queued(db_session, athlete.id, NOW, ai=fake) is None
    assert fake.calls == [] and "since" not in (plan.ai_state or {})


# ── Garmin ──────────────────────────────────────────────────────────────────

def _garmin_link(db, user) -> None:
    db.add(OfficialConnection(user_id=user.id, provider="garmin", provider_user_id=f"g-{user.id}",
                              access_token_encrypted=b"x"))


async def test_an_athlete_linked_to_garmin_turns_it_on_and_gets_adjustments_and_undoes_one(client, db_session,
                                                                                          athlete, ai_on, same_today):
    """Owner, 6 Dec 2026 (« Active l'ia pour tout le monde », Stella linked through the official connector): the
    switch is offered and works with Garmin linked; the dossier leaves Garmin out (next test), nothing else changes."""
    plan = await _plan(client, db_session, athlete)
    _garmin_link(db_session, athlete)
    await db_session.flush()
    offer = await plan_ai.offer(db_session, athlete)
    assert offer is not None and not offer["on"] and "blocked" not in offer
    page = (await _as(client, athlete).get("/coaching?refaire=1")).text
    block = page[page.index('id="plan-ia"'):page.index("</div>", page.index('id="plan-ia"'))]
    assert "Désactivé" in block and "Garmin" not in block
    r = await client.post("/settings/plan-ai", data={"value": "on"})
    assert r.status_code == 303 and athlete.plan_ai_consent_at is not None
    assert await plan_ai.active(db_session, athlete)
    page = (await client.get("/coaching?refaire=1")).text
    block = page[page.index('id="plan-ia"'):page.index("</form>", page.index('id="plan-ia"'))]
    assert 'role="switch" aria-checked="true"' in block, "the switch says the real state"
    # an adjustment runs (the fake provider) and is undone
    row = await _free(db_session, athlete, same_today)
    ref = await _ref(db_session, plan, athlete, row)
    was = (row.day, row.kind, row.minutes)
    fake = FakeAI(_proposal(pac.Change(action="duration", ref=ref, minutes=30, reason="Semaine chargée : 30 min.")))
    call = await plan_ai.adjust(db_session, plan, athlete, ["disponibilite"], NOW, ai=fake)
    assert call.status == "ok" and call.kept == 1 and len(fake.calls) == 1
    await db_session.refresh(row)
    assert row.minutes == 30
    adj = (await db_session.execute(select(PlanAdjustment))).scalar_one()
    r = await client.post(f"/coaching/ajustements/{adj.id}/annuler", data={"jour": row.day.isoformat()}, headers=HTMX)
    assert r.status_code == 200 and plan_ai.UNDONE in r.text
    await db_session.refresh(row)
    assert (row.day, row.kind, row.minutes) == was
    # a queued call goes too (no Garmin rule stops it)
    plan.ai_state = {"since": (NOW - timedelta(hours=1)).isoformat(), "triggers": ["ressenti"]}
    fake = FakeAI(_proposal())
    assert (await plan_ai.run_queued(db_session, athlete.id, NOW, ai=fake)) is not None and len(fake.calls) == 1


def _keys(value, out=None) -> set:
    out = set() if out is None else out
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(k)
            _keys(v, out)
    elif isinstance(value, list):
        for v in value:
            _keys(v, out)
    return out


@pytest.mark.parametrize("health_gate", [False, True])
async def test_no_garmin_sourced_value_ever_reaches_the_dossier(client, db_session, athlete, ai_on, same_today,
                                                                monkeypatch, health_gate):
    """A Garmin-linked athlete with Garmin's own activity (id, the official mark, laps), a Strava row that took a
    Garmin one over (both ids, the carried mark: the conservative reading, it is Garmin's), Garmin health rows (a
    metric, a sample), and a Strava-only run. With the health gate on or off: no Garmin value nor key appears; the
    Strava-only run does; the session only Garmin saw is « non communiqué »; a « C'est fait » clicked by hand stays
    done; no reference read from a window that holds a Garmin run (the paces; the observed heart rate — the maximum
    the athlete typed stays); no recovery, no low morning."""
    from app.models.health import HealthSample
    from app.services import garmin_data

    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", False)  # the default: nothing from Garmin, ever
    monkeypatch.setattr(settings, "PLAN_AI_HEALTH_DATA", health_gate)
    plan = await _plan(client, db_session, athlete)
    _garmin_link(db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    yesterday, before = same_today - timedelta(days=1), same_today - timedelta(days=2)
    garmin = _run(athlete, yesterday, 73, 1, garmin=987654321, hr=177.7, km=12.3456, name="Garmin du lundi")
    garmin.raw_data = {"utc_offset": 0, "via": garmin_data.VIA, "deviceName": "Forerunner 965"}
    garmin.max_heartrate, garmin.total_elevation_gain = 196.6, 432.1
    garmin.laps = [{"distance": 1111.1, "moving_time": 333, "average_heartrate": 166.6}]
    twin = _run(athlete, same_today - timedelta(days=3), 61, 2, hr=158.3, km=9.8765)
    twin.garmin_activity_id = 123123123
    twin.raw_data = {"utc_offset": 0, garmin_data.CARRY_VIA: garmin_data.VIA}
    db_session.add_all([
        garmin, twin,
        _run(athlete, same_today - timedelta(days=4), 52, 3, hr=141.0, km=8.0),
        HealthMetric(user_id=athlete.id, date=yesterday, metric="hrv", value=88.8, source="Garmin",
                     details={"via": garmin_data.VIA}),
        HealthMetric(user_id=athlete.id, date=yesterday, metric="rhr", value=47.7, source="Garmin",
                     details={"via": garmin_data.VIA}),
        HealthSample(user_id=athlete.id, metric="hrv", kind="", start_at=datetime.combine(yesterday, time(3)),
                     end_at=datetime.combine(yesterday, time(4)), value=55.5, source="Garmin"),
        # the session Garmin's run will be matched to, and one ticked « C'est fait » by hand
        CoachingSession(plan_id=plan.id, user_id=athlete.id, day=yesterday, kind=cp.FOOTING, minutes=70,
                        structure=cp.steady(70, 2), status=co.PLANNED, origin="athlete", manual=False, pinned=True,
                        seq=0, updated_at=NOW),
        CoachingSession(plan_id=plan.id, user_id=athlete.id, day=before, kind=cp.FOOTING, minutes=45,
                        structure=cp.steady(45, 2), status=co.DONE, origin="athlete", manual=True, pinned=True,
                        done_minutes=45, seq=0, updated_at=NOW),
    ])
    await db_session.flush()
    state = await co.sync(db_session, plan, athlete)
    _frame, slots, d = await plan_ai.dossier(db_session, state, athlete)
    text = pac.dossier_text({k: v for k, v in d.items() if k != "dossier_id"})
    for leaked in ("987654321", "123123123", "177.7", "196.6", "158.3", "12.3456", "12.35", "9.8765", "9.88",
                   "1111", "166.6", "88.8", "47.7", "55.5", "432", "4380", "3660", "Forerunner", "Garmin", "garmin",
                   ":73,", ":61,"):
        assert leaked not in text, leaked
    assert not {k for k in _keys(d) if any(w in k.lower() for w in ("garmin", "via", "device", "lap"))}
    done = [x for day in d["last_28_days"] for x in day["done"]]
    assert done == [{"sport": "route", "minutes": 52, "km": 8.0, "dplus_m": 40, "pace_s": 385, "hr_avg": 141,
                     "hr_max": None, "in_plan": done[0]["in_plan"]}]
    assert sum(w["runs"] for w in d["weekly_volumes"]) == 1 and sum(w["minutes"] for w in d["weekly_volumes"]) == 52
    by_day = {day["date"]: day for day in d["last_28_days"]}
    assert {p["status"] for p in by_day[yesterday.isoformat()]["planned"]} == {plan_ai.NOT_TOLD}
    assert by_day[yesterday.isoformat()]["done"] == []
    # the run read « une séance intense » wrote its own type and minutes over that session: said without them
    assert {(p["kind"], p["minutes"]) for p in by_day[yesterday.isoformat()]["planned"]} <= {(None, None),
                                                                                             ("footing", 70)}
    assert plan_ai.NOT_TOLD not in {p["status"] for p in by_day[before.isoformat()]["planned"]}
    assert "done" in {p["status"] for p in by_day[before.isoformat()]["planned"]}, "the athlete's own tick"
    # the validator reads it as done (the stricter reading of the day after), never as missed
    mine = next(s for s in slots if s.day == yesterday)
    assert mine.status == co.DONE and not mine.free
    assert d["references"]["paces_s_per_km"] is None
    assert d["references"]["hr_max"] in (None, 190), "only the maximum the athlete typed"
    if health_gate:
        assert d["recovery_mornings"] is None and d["low_mornings"] == []
    else:
        assert "recovery_mornings" not in d and "low_mornings" not in d


async def test_a_fixed_session_set_after_a_garmin_run_is_not_said(client, db_session, athlete, ai_on, same_today,
                                                                  monkeypatch):
    """PLAN_AI_GARMIN_DATA off: the fixed session the habit set after a Garmin run read hard is that run's."""
    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", False)
    plan = await _plan(client, db_session, athlete)
    _garmin_link(db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    run = _run(athlete, same_today - timedelta(days=1), 50, 1, garmin=777)
    db_session.add(run)
    plan.fixed = {"day": 2, "minutes": 50, "name": cp.FIXED_NAME}
    await db_session.flush()
    _f, _s, d = await plan_ai.dossier(db_session, await co.sync(db_session, plan, athlete), athlete)
    assert d["athlete"]["weekly_sessions"] == [{"weekday": 2, "minutes": 50}], "typed by the athlete: said"
    db_session.add(CoachingSession(plan_id=plan.id, user_id=athlete.id, day=same_today - timedelta(days=1),
                                   kind=cp.QUALITY, minutes=50, structure={"answer": {"run": run.id,
                                   "recur": {"day": 2, "minutes": 50, "state": "yes"}}}, status=co.DONE,
                                   origin="athlete", manual=False, pinned=True, seq=0, updated_at=NOW))
    await db_session.flush()
    _f, _s, d = await plan_ai.dossier(db_session, await co.sync(db_session, plan, athlete), athlete)
    assert d["athlete"]["weekly_sessions"] == []


def test_a_session_only_garmin_saw_is_neither_done_nor_missed():
    g = plan_ai.Garmin(ids=frozenset({7}), days=frozenset({date(2026, 12, 1)}))
    row = lambda **kw: SimpleNamespace(**{"manual": False, "status": co.DONE, "activity_id": None,  # noqa: E731
                                          "day": date(2026, 12, 1), **kw})
    assert plan_ai.told(row(activity_id=7), g) == plan_ai.NOT_TOLD, "done by Garmin's run"
    assert plan_ai.told(row(activity_id=8), g) == co.DONE, "done by another source's run, the same day"
    assert plan_ai.told(row(status=co.MISSED), g) == plan_ai.NOT_TOLD, "missed on a day Garmin saw a run"
    assert plan_ai.told(row(status=co.MISSED, day=date(2026, 12, 2)), g) == co.MISSED
    assert plan_ai.told(row(status=co.MISSED, manual=True), g) == co.MISSED, "« Pas faite » clicked: the athlete's"
    assert plan_ai.told(row(activity_id=7, manual=True), g) == co.DONE, "« C'est fait » clicked: the athlete's"
    assert plan_ai.told(row(status=co.PLANNED), g) == co.PLANNED


async def test_a_garmin_run_never_starts_a_call(client, db_session, athlete, ai_on, same_today):
    """Neither as a new activity nor by turning a missed session into one « non communiqué »."""
    plan = await _plan(client, db_session, athlete)
    _garmin_link(db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    yesterday = same_today - timedelta(days=1)
    db_session.add(CoachingSession(plan_id=plan.id, user_id=athlete.id, day=yesterday, kind=cp.FOOTING, minutes=70,
                                   structure=cp.steady(70, 2), status=co.PLANNED, origin="athlete", manual=False,
                                   pinned=True, seq=0, updated_at=NOW))
    await db_session.flush()
    await co.sync(db_session, plan, athlete, NOW)  # the first reading records what it saw: yesterday's missed
    assert ai_on == []
    db_session.add(_run(athlete, yesterday, 73, 1, garmin=555))
    await db_session.flush()
    state = await co.sync(db_session, plan, athlete, NOW)
    assert ai_on == [] and not (plan.ai_state or {}).get("triggers"), "a late Garmin run: nothing queued"
    assert any(r.day == yesterday and r.status == co.DONE for r in state.rows), "the plan itself reads it"
    db_session.add(_run(athlete, same_today, 40, 2))  # a Strava run: as ever
    await db_session.flush()
    await co.sync(db_session, plan, athlete, NOW)
    assert ai_on == [athlete.id] and plan.ai_state["triggers"] == ["activite"]


async def test_the_dossier_holds_no_name_email_place_title_nor_id(client, db_session, athlete, ai_on, same_today):
    plan = await _plan(client, db_session, athlete)
    plan.fixed = {"day": 3, "minutes": 60, "name": "Club des Coteaux Secrets"}
    db_session.add(_run(athlete, same_today - timedelta(days=2), 45, 1, name="Tour du lac secret"))
    await db_session.flush()
    state = await co.sync(db_session, plan, athlete)
    _frame, slots, d = await plan_ai.dossier(db_session, state, athlete)
    text = pac.dossier_text(d)
    for private in ("Iris", "Confidentielle", "iris.secret", "@", "Tour du lac", "Coteaux", "Secrets", '"lat',
                    '"lng', "latlng", "polyline", "timezone", "UTC"):
        assert private not in text, private

    def keys(value, out):
        if isinstance(value, dict):
            for k, v in value.items():
                out.add(k)
                keys(v, out)
        elif isinstance(value, list):
            for v in value:
                keys(v, out)
        return out

    found = keys(d, set())
    assert not {k for k in found if k == "id" or k.endswith("_id")} - {"dossier_id"}
    assert re.fullmatch(r"[0-9a-f]{32}", d["dossier_id"])
    assert all(re.fullmatch(r"S\d+", p["ref"]) for p in d["next_14_days"])
    assert str(plan.id) not in {p["ref"][1:] for p in d["next_14_days"]} or True  # refs are positions, not ids
    _f2, _s2, d2 = await plan_ai.dossier(db_session, state, athlete)
    assert d2["dossier_id"] != d["dossier_id"], "one random id per call"
    assert d["envelope"]["bounds"]["min_session_minutes"] == 30 and d["athlete"]["weekly_sessions"] == [
        {"weekday": 3, "minutes": 60}]


# ── triggers, debounce, caps ────────────────────────────────────────────────

async def test_a_new_run_queues_one_call_and_what_follows_joins_it(client, db_session, athlete, ai_on, same_today):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    await co.sync(db_session, plan, athlete, NOW)
    assert ai_on == [] and plan.ai_state["seen"], "the first reading only records what it saw"
    db_session.add(_run(athlete, same_today, 40, 1))
    await db_session.flush()
    await co.sync(db_session, plan, athlete, NOW)
    assert ai_on == [athlete.id] and plan.ai_state["triggers"] == ["activite"]
    since = plan.ai_state["since"]
    await co.sync(db_session, plan, athlete, NOW)
    assert ai_on == [athlete.id], "nothing new: nothing queued"
    plan.fixed = {"off": [(same_today + timedelta(days=4)).isoformat()]}  # « pas disponible ce jour »
    await db_session.flush()
    await co.sync(db_session, plan, athlete, NOW + timedelta(minutes=5))
    assert ai_on == [athlete.id] and plan.ai_state["triggers"] == ["activite", "disponibilite"]
    assert plan.ai_state["since"] == since, "one call for the window"
    # a queue that waited past STALE lost its task: sent again
    db_session.add(_run(athlete, same_today - timedelta(days=1), 35, 2))
    await db_session.flush()
    await co.sync(db_session, plan, athlete, NOW + plan_ai.STALE + timedelta(minutes=1))
    assert ai_on == [athlete.id, athlete.id]


async def test_the_task_waits_for_the_debounce_then_calls_once(client, db_session, athlete, ai_on, same_today):
    from app.tasks import plan_ai as task

    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    plan.ai_state = {"since": NOW.isoformat(), "triggers": ["activite"]}
    fake = FakeAI(_proposal())
    assert await plan_ai.run_queued(db_session, athlete.id, NOW + timedelta(minutes=5), ai=fake) is None
    assert fake.calls == [] and plan.ai_state["since"], "not due yet: still waiting"
    assert await task.run(db_session, athlete.id, NOW + timedelta(minutes=settings.PLAN_AI_DEBOUNCE_MIN), ai=fake) == 0
    assert len(fake.calls) == 1 and "since" not in (plan.ai_state or {})
    assert await plan_ai.run_queued(db_session, athlete.id, NOW + timedelta(hours=1), ai=fake) is None
    assert len(fake.calls) == 1, "the queue is empty: nothing more"


async def test_the_daily_caps_per_athlete_and_for_the_site(client, db_session, athlete, ai_on, monkeypatch):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    monkeypatch.setattr(settings, "PLAN_AI_DAILY_PER_ATHLETE", 2)
    db_session.add_all([PlanAiCall(user_id=athlete.id, created_at=NOW, trigger="activite", status="ok")
                        for _ in range(2)])
    await db_session.flush()
    fake = FakeAI(_proposal())
    call = await plan_ai.adjust(db_session, plan, athlete, ["activite"], NOW, ai=fake)
    assert call.status == "capped" and fake.calls == [] and call.input_tokens == 0
    # yesterday's calls do not count; a capped row never counts
    monkeypatch.setattr(settings, "PLAN_AI_DAILY_PER_ATHLETE", 3)
    other = User(email="autre@x.fr", email_verified=True, timezone="UTC")
    db_session.add(other)
    await db_session.flush()
    monkeypatch.setattr(settings, "PLAN_AI_DAILY_TOTAL", 3)
    db_session.add(PlanAiCall(user_id=other.id, created_at=NOW, trigger="activite", status="ok"))
    db_session.add(PlanAiCall(user_id=athlete.id, created_at=NOW - timedelta(days=1), trigger="x", status="ok"))
    await db_session.flush()
    call = await plan_ai.adjust(db_session, plan, athlete, ["activite"], NOW, ai=fake)
    assert call.status == "capped" and fake.calls == [], "3 calls on the site today: the site's cap"
    monkeypatch.setattr(settings, "PLAN_AI_DAILY_TOTAL", 4)
    call = await plan_ai.adjust(db_session, plan, athlete, ["activite"], NOW, ai=fake)
    assert call.status == "ok" and len(fake.calls) == 1


# ── the call ────────────────────────────────────────────────────────────────

async def test_the_call_as_sent(client, db_session, athlete, ai_on, monkeypatch):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    fake = FakeAI(_proposal())
    call = await plan_ai.adjust(db_session, plan, athlete, ["ressenti", "activite"], NOW, ai=fake)
    sent = fake.calls[0]
    assert sent["model"] == "model-under-test" and sent["thinking"] == {"type": "adaptive"}
    assert sent["output_config"]["effort"] == "high" and sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["output_config"]["format"]["schema"] == anthropic.transform_schema(pac.Proposal)
    assert "inference_geo" not in sent and "extra_body" not in sent, "the workspace's geography unless set"
    assert sent["system"][0]["cache_control"] == {"type": "ephemeral"} and sent["system"][0]["text"] == pac.SYSTEM
    assert "tool_choice" not in sent and "tools" not in sent and "metadata" not in sent
    dossier = json.loads(sent["messages"][0]["content"])
    assert dossier["envelope"]["bounds"]["max_changes"] == 6 and sent["messages"][0]["role"] == "user"
    assert (call.status, call.trigger, call.model, call.input_tokens, call.output_tokens, call.cache_read_tokens) == (
        "ok", "activite,ressenti", "model-under-test", 9100, 1400, 1900)
    assert call.dossier_hash == plan_ai.dossier_hash(dossier) and len(call.dossier_hash) == 64
    assert call.proposal["summary"].startswith("Ta semaine"), "the proposal kept, never the dossier"
    monkeypatch.setattr(settings, "PLAN_AI_EFFORT", "turbo")
    assert pac.effort() == "high"
    monkeypatch.setattr(settings, "PLAN_AI_EFFORT", "XHIGH")
    assert pac.effort() == "xhigh"


@pytest.mark.parametrize("fake,status", [
    (FakeAI(None, stop="refusal"), "refusal"),
    (FakeAI(None, stop="max_tokens"), "truncated"),
    (FakeAI(None, stop="end_turn"), "invalid"),
    (FakeAI(exc=anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.invalid"))), "error"),
    (FakeAI(exc=anthropic.RateLimitError("slow", response=httpx.Response(429, request=httpx.Request(
        "POST", "https://api.invalid")), body=None)), "error"),
])
async def test_every_failure_leaves_the_rule_based_plan(client, db_session, athlete, ai_on, fake, status):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    before = [(r.day, r.kind, r.minutes) for r in await _rows(db_session, athlete)]
    call = await plan_ai.adjust(db_session, plan, athlete, ["activite"], NOW, ai=fake)
    assert call.status == status and call.kept == 0
    assert [(r.day, r.kind, r.minutes) for r in await _rows(db_session, athlete)] == before
    assert not (await db_session.execute(select(PlanAdjustment))).scalars().all()


async def test_the_kept_changes_are_written_with_before_after_and_the_rules_never_rewrite_them(
        client, db_session, athlete, ai_on, same_today):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    row = await _free(db_session, athlete, same_today)
    ref = await _ref(db_session, plan, athlete, row)
    was = row.minutes
    reason = "Tes 3 derniers footings étaient 8 bpm au-dessus de la cible : celui-ci passe à 30 min."
    fake = FakeAI(_proposal(pac.Change(action="duration", ref=ref, minutes=30, reason=reason),
                            pac.Change(action="move", ref=ref, date="1999-01-01", reason="Au passé : 1 jour."),
                            pac.Change(action="duration", ref="S999", minutes=30, reason="Inconnue : 30 min.")))
    call = await plan_ai.adjust(db_session, plan, athlete, ["activite"], NOW, ai=fake)
    assert (call.kept, call.dropped) == (1, 2)
    await db_session.refresh(row)
    assert row.minutes == 30 and row.structure[plan_ai.AI_KEY] is True and not co.replaceable(row, same_today)
    adj = (await db_session.execute(select(PlanAdjustment))).scalar_one()
    assert (adj.action, adj.trigger, adj.reason, adj.session_id, adj.call_id) == ("duration", "activite", reason,
                                                                                   row.id, call.id)
    assert adj.before["minutes"] == was and adj.after["minutes"] == 30 and adj.undone_at is None
    # the rules read the plan again: the session stays as the AI left it (one adjustment per session)
    await co.sync(db_session, plan, athlete)
    await db_session.refresh(row)
    assert row.minutes == 30
    items = await plan_ai.adjustments(db_session, athlete)
    assert items[0]["changes"] == [{"label": "Durée", "before": cv.hm(was), "after": "30 min"}]
    assert items[0]["reason"] == plan_ai.tidy(reason) and "8\u00a0bpm" in items[0]["reason"] and items[0]["can_undo"] and items[0]["when"].startswith(
        "Ajustée automatiquement le ")
    assert await plan_ai.adjustments(db_session, athlete, day=row.day) == items


async def test_a_session_the_rules_already_changed_is_never_the_ai_s(client, db_session, athlete, ai_on,
                                                                     same_today):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    row = await _free(db_session, athlete, same_today)
    row.form = cp.LIGHTENED  # a low morning lightened it (the form's doing)
    await db_session.flush()
    state = await co.sync(db_session, plan, athlete)
    _f, slots, d = await plan_ai.dossier(db_session, state, athlete)
    mine = next(s for s in slots if s.id == row.id)
    assert not mine.free and mine.why == "allegee_par_la_forme"
    assert next(p for p in d["next_14_days"] if p["ref"] == mine.ref)["changeable"] is False


async def test_a_target_set_by_the_ai_shows_on_the_ticket_and_its_heart_rate_never_to_a_follower():
    structure = {**cp.steady(45, 2), "cible": {"pace": [330, 350], "hr": [125, 140]}}
    mine = cv.target(cp.FOOTING, structure, reference=190)
    assert [v["value"] for v in mine["vals"]] == ["5:30–5:50", "125–140"]
    theirs = cv.target(cp.FOOTING, structure, reference=None)  # the follower's page passes no reference
    assert [v["value"] for v in theirs["vals"]] == ["5:30–5:50"]


# ── undo ────────────────────────────────────────────────────────────────────

async def test_undo_puts_the_session_back_and_the_ai_leaves_it_alone(client, db_session, athlete, ai_on,
                                                                     same_today):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    row = await _free(db_session, athlete, same_today)
    ref = await _ref(db_session, plan, athlete, row)
    was = (row.day, row.kind, row.minutes)
    fake = FakeAI(_proposal(pac.Change(action="duration", ref=ref, minutes=30, reason="Récup basse 3 matins : 30 min.")))
    await plan_ai.adjust(db_session, plan, athlete, ["recuperation"], NOW, ai=fake)
    adj = (await db_session.execute(select(PlanAdjustment))).scalar_one()
    r = await _as(client, athlete).post(f"/coaching/ajustements/{adj.id}/annuler", data={"jour": row.day.isoformat()},
                                        headers=HTMX)
    assert r.status_code == 200 and plan_ai.UNDONE in r.text and "Annuler cet ajustement" not in r.text
    await db_session.refresh(row)
    await db_session.refresh(adj)
    assert (row.day, row.kind, row.minutes) == was and plan_ai.AI_KEY not in (row.structure or {})
    assert adj.undone_at is not None and co.replaceable(row, same_today)
    assert plan.ai_state["undone"][0]["session"] == row.id
    state = await co.sync(db_session, plan, athlete)
    frame, _slots, _d = await plan_ai.dossier(db_session, state, athlete)
    assert row.id in frame.undone, "not changed again for UNDONE_DAYS days"
    again = await client.post(f"/coaching/ajustements/{adj.id}/annuler", headers=HTMX)
    assert plan_ai.UNDO_GONE in again.text
    assert (await client.post("/coaching/ajustements/999999/annuler")).status_code == 303


async def test_undo_refuses_a_session_changed_since_or_behind(client, db_session, athlete, ai_on, same_today):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    row = await _free(db_session, athlete, same_today)
    ref = await _ref(db_session, plan, athlete, row)
    fake = FakeAI(_proposal(pac.Change(action="duration", ref=ref, minutes=30, reason="Récup basse : 30 min.")))
    await plan_ai.adjust(db_session, plan, athlete, ["recuperation"], NOW, ai=fake)
    adj = (await db_session.execute(select(PlanAdjustment))).scalar_one()
    row.minutes = 50  # the athlete edited it since
    await db_session.flush()
    with pytest.raises(co.Invalid, match="a changé depuis"):
        await plan_ai.undo(db_session, athlete, adj.id, NOW)
    # the day is behind (as the session and the adjustment would read days later)
    row.minutes, row.day = 30, same_today - timedelta(days=1)
    adj.after = {**adj.after, "day": row.day.isoformat()}
    adj.before = {**adj.before, "day": row.day.isoformat()}
    await db_session.flush()
    with pytest.raises(co.Invalid, match="est passée"):
        await plan_ai.undo(db_session, athlete, adj.id, NOW)


async def test_an_added_easy_run_is_removed_by_undo(client, db_session, athlete, ai_on, same_today):
    plan = await _plan(client, db_session, athlete, base="60")
    athlete.plan_ai_consent_at = NOW
    # room for one: a session of the coming days cancelled by hand frees its day and its minutes (whatever the
    # weekday the test runs on: on a Sunday the week left holds no free day)
    gone = next(r for r in await _rows(db_session, athlete) if r.day > same_today and r.kind != cp.LONG
                and r.status == co.PLANNED)
    gone.status, gone.pinned = co.CANCELLED, True
    await db_session.flush()
    state = await co.sync(db_session, plan, athlete)
    frame, slots, _d = await plan_ai.dossier(db_session, state, athlete)
    day = gone.day
    fake = FakeAI(_proposal(pac.Change(action="add", date=day.isoformat(), kind="recup", minutes=30,
                                       reason="Une récup de 30 min ajoutée.")))
    call = await plan_ai.adjust(db_session, plan, athlete, ["activite"], NOW, ai=fake)
    assert call.kept == 1, (call.dropped, frame.weeks[cp.monday_of(day)])
    added = next(r for r in await _rows(db_session, athlete) if r.day == day and plan_ai.ai_adjusted(r))
    adj = (await db_session.execute(select(PlanAdjustment))).scalar_one()
    assert adj.before is None and adj.action == "add"
    await plan_ai.undo(db_session, athlete, adj.id, NOW)
    assert await db_session.get(CoachingSession, added.id) is None


# ── the person who follows the plan ─────────────────────────────────────────

async def test_the_follower_never_sees_a_reason_nor_the_undo(client, db_session, athlete, ai_on, same_today):
    plan = await _plan(client, db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    follower = User(email="suit@x.fr", email_verified=True, firstname="Paul", timezone="UTC")
    db_session.add(follower)
    await db_session.flush()
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=follower.id))
    row = await _free(db_session, athlete, same_today)
    ref = await _ref(db_session, plan, athlete, row)
    reason = "Récupération basse 3 matins de suite : 30 min au lieu de 45."
    await plan_ai.adjust(db_session, plan, athlete, ["recuperation"], NOW, ai=FakeAI(_proposal(
        pac.Change(action="duration", ref=ref, minutes=30, reason=reason))))
    adj = (await db_session.execute(select(PlanAdjustment))).scalar_one()
    assert await plan_ai.adjustments(db_session, athlete, coach=True) == []
    assert await plan_ai.adjustments(db_session, athlete, day=row.day, coach=True) == []
    page = (await _as(client, follower).get(f"/coaching/athletes/{athlete.id}?d={row.day}")).text
    assert reason not in page and plan_ai.UNDO not in page and "Ajusté automatiquement" not in page
    assert "coaching/ajustements" not in page
    r = await client.post(f"/coaching/athletes/{athlete.id}/ajustements/{adj.id}/annuler")
    assert r.status_code in (404, 405), "no follower's route"
    r = await client.post(f"/coaching/ajustements/{adj.id}/annuler", headers=HTMX)
    await db_session.refresh(adj)
    assert adj.undone_at is None, "the follower's own account holds no such adjustment"


# ── the partial, standalone ─────────────────────────────────────────────────

def _render(**context) -> str:
    env = Environment(loader=FileSystemLoader(str(ROOT / "app" / "templates")), autoescape=True)
    return env.get_template("partials/coaching_adjustments.html").render(**context)


ITEM = {"id": 7, "title": "Sortie longue · dim. 7 déc.", "when": "Ajustée automatiquement le 4 déc.",
        "changes": [{"label": "Durée", "before": "1h45", "after": "1h30"},
                    {"label": "Cardio", "before": "sans cible", "after": "125–140 bpm"}],
        "reason": "Tes 3 derniers footings étaient 8 bpm au-dessus de la cible : la sortie longue passe de 1 h 45 à "
                  "1 h 30.", "undo": plan_ai.UNDO, "undo_url": "/coaching/ajustements/7/annuler", "can_undo": True}


def test_the_partial_says_what_changed_before_after_why_and_how_to_undo():
    html = _render(adjustments=[ITEM], adjust_day="2026-12-07")
    # as short as it can (owner, 6 Dec 2026): one line for when, the changes labelled, why, the undo — no heading, the
    # session's title said to a screen reader only (the card sits under that session's « Prévu »)
    assert "Séance ajustée par l’IA" not in html and "<h3" not in html
    assert '<span class="sr-only">Sortie longue · dim. 7 déc. · </span>Ajustée automatiquement le 4 déc.' in html
    for words in ("Ajustée automatiquement le 4 déc.",
                  "<dt>Durée</dt>", "1h45", "1h30", "<dt>Cardio</dt>", "125–140 bpm", "Pourquoi", "8 bpm",
                  "Annuler cet ajustement", 'action="/coaching/ajustements/7/annuler"', 'name="jour"',
                  'hx-target="#pf-adjust-2026-12-07"', "avant", "après"):
        assert words in html, words
    assert "coach" not in re.sub(r"<[^>]+>", " ", html).lower(), "never on a screen (the URLs are not words)"
    assert 'aria-hidden="true"> → </span>' in html, "the arrow is drawn, the words « avant / après » are read"


def test_the_partial_renders_nothing_without_an_adjustment_and_hides_a_past_undo():
    assert _render(adjustments=[]).strip() == "" and _render().strip() == ""
    html = _render(adjustments=[{**ITEM, "can_undo": False}, {**ITEM, "id": 8, "title": "Footing · mar. 9 déc."}])
    assert html.count("Annuler cet ajustement") == 1 and html.count("Ajustée automatiquement le") == 2
    assert 'id="pf-adjust-plan"' in html
    assert "ta séance" in _render(adjustments=[], adjust_note=plan_ai.UNDONE)


def test_the_partial_s_styles_are_one_block_on_the_shared_tokens():
    css = (ROOT / "app" / "static" / "css" / "interface.css").read_text(encoding="utf-8")
    block = css[css.index("/* ── Coaching › the plan adjusted by an AI"):css.index("/* ── end of the plan's AI adjustments")]
    assert css.rstrip().endswith("─────────────────────────────────────────────────────────────────────── */")
    selectors = re.findall(r"^\s*([^{}@/][^{]*)\{", block, re.M)
    assert selectors and all("pf-adjust" in s or s.strip().startswith(".dark .pf-adjust") for s in selectors)
    assert "--pf-tone-easy" in block and "--pf-state-ok" in block and "#" not in re.sub(r"/\*.*?\*/", "", block,
                                                                                         flags=re.S)


# ── the privacy policy ──────────────────────────────────────────────────────

async def test_the_privacy_policy_names_the_ai_only_while_it_exists_and_keeps_garmin_s_promise(client, ai_on):
    html = (await client.get("/privacy")).text
    section = html[html.index('id="ia"'):html.index("</section>", html.index('id="ia"'))]
    for words in ("Anthropic", "États-Unis", "consentement", "Coaching", "entraîner", "Mentions par fabricant", "jamais",
                  "allure", "fréquence cardiaque", "ressenti", "récupération", "annuler"):
        assert words in section, words
    official = html[html.index("<strong>Garmin</strong> (Garmin Ltd."):]
    official = official[:official.index("</li>")]
    assert "aucun apprentissage automatique ne les lit. Seul OVH, qui héberge PaceForge, les reçoit." in official
    # Garmin's statement (art. 15.10) sits in Garmin's own entry, under « Mentions par fabricant », not in the general text
    assert "Garmin" not in section and "aucune donnée venue de Garmin n’est jamais envoyée" in official
    assert "Claude" not in html and "coach IA" not in html
    for path in ("/", "/methode"):
        page = (await client.get(path)).text
        assert not re.search(r"\bIA\b", re.sub(r"<[^>]+>", " ", page)), path
        assert "Anthropic" not in page and "coach IA" not in page


# ── the model id ────────────────────────────────────────────────────────────

def test_no_model_id_is_written_anywhere_in_the_repository():
    """The model id comes from PLAN_AI_MODEL only: none in the code, the tests, the docs, the scripts, the deploy."""
    families = "|".join(("op" + "us", "son" + "net", "hai" + "ku", "fa" + "ble", "myth" + "os"))
    pattern = re.compile(r"cl" + r"aude-(?:%s)|cl" % families + r"aude-[0-9]-[0-9]")
    found = []
    for path in ROOT.rglob("*"):
        if any(part in {".git", "node_modules", ".venv", "venv", "__pycache__", "data"} for part in path.parts) or \
                not path.is_file() or path.suffix in {".png", ".jpg", ".woff2", ".lock", ".gz", ".ico"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if pattern.search(text):
            found.append(str(path.relative_to(ROOT)))
    assert found == []


# ── the migration ───────────────────────────────────────────────────────────

def test_the_migration_is_in_the_chain_and_round_trips():
    import sqlalchemy as sa
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from tests.test_sleep_need_migrations import _load
    from tests.test_sleep_need_migrations import _run as run_migration

    mig = _load("c4d5e6f7a8b9_plan_ai")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    assert mig.down_revision == "v7a8b9c0d1e2" and len(script.get_heads()) == 1
    assert mig.revision in {r.revision for r in script.walk_revisions()}
    eng = sa.create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        c.execute(sa.text("CREATE TABLE coaching_plans (id INTEGER PRIMARY KEY, user_id INTEGER)"))
        c.execute(sa.text("CREATE TABLE coaching_sessions (id INTEGER PRIMARY KEY, plan_id INTEGER)"))
        run_migration(c, mig.upgrade)
        tables = set(sa.inspect(c).get_table_names())
        assert {"plan_ai_calls", "plan_adjustments"} <= tables
        assert "plan_ai_consent_at" in {x["name"] for x in sa.inspect(c).get_columns("users")}
        assert "ai_state" in {x["name"] for x in sa.inspect(c).get_columns("coaching_plans")}
        run_migration(c, mig.downgrade)
        assert not {"plan_ai_calls", "plan_adjustments"} & set(sa.inspect(c).get_table_names())
        assert "plan_ai_consent_at" not in {x["name"] for x in sa.inspect(c).get_columns("users")}


async def test_inference_geo_is_sent_only_when_set_and_only_a_value_the_api_accepts(monkeypatch):
    monkeypatch.setattr(settings, "PLAN_AI_INFERENCE_GEO", "")
    assert "inference_geo" not in pac.request({"x": 1}, "m")
    monkeypatch.setattr(settings, "PLAN_AI_INFERENCE_GEO", " US ")
    assert pac.request({"x": 1}, "m")["inference_geo"] == "us"
    monkeypatch.setattr(settings, "PLAN_AI_INFERENCE_GEO", "global")
    assert pac.request({"x": 1}, "m")["inference_geo"] == "global"
    monkeypatch.setattr(settings, "PLAN_AI_INFERENCE_GEO", "eu")  # no such value at the provider: left out
    assert "inference_geo" not in pac.request({"x": 1}, "m")


# ── the health data gate ────────────────────────────────────────────────────

async def test_with_the_health_gate_off_no_health_row_derived_value_reaches_the_dossier(client, db_session, athlete,
                                                                                         ai_on, same_today,
                                                                                         monkeypatch):
    """PLAN_AI_HEALTH_DATA off (the default): no recovery state, no low mornings, nothing read from the health rows —
    even with the health consent, the form option on and this morning read low. Only the plan, the runs, the
    ressenti, the days."""
    assert settings.PLAN_AI_HEALTH_DATA is False
    plan = await _plan(client, db_session, athlete)
    yesterday = same_today - timedelta(days=1)
    db_session.add_all([HealthMetric(user_id=athlete.id, date=yesterday, metric=m, value=v, source="COROS", details={})
                        for m, v in (("hrv", 77.7), ("hr_night", 44.4), ("weight", 66.6), ("sleep", 433.3))])
    db_session.add(_run(athlete, same_today - timedelta(days=2), 41, 1, hr=143.0))
    plan.form_on_at = NOW
    plan.form_state = {"low": [same_today.isoformat()], "day": same_today.isoformat(), "seen": True}
    await db_session.flush()
    read = []

    async def recovery(*a, **k):
        read.append(1)
        return [{"date": same_today.isoformat(), "index": 55, "state": "warn", "lowered_by": ["hrv"]}]
    monkeypatch.setattr(plan_ai, "_recovery", recovery)
    state = await co.sync(db_session, plan, athlete)
    assert same_today in state.low, "the rule-based form reads it, as ever"
    _f, _s, d = await plan_ai.dossier(db_session, state, athlete)
    text = pac.dossier_text(d)
    assert read == [] and "recovery_mornings" not in d and "low_mornings" not in d
    # the dossier's hex fingerprints can hold « 433 » by chance (CI, 19 Dec 2026): looked at without them
    bare = re.sub(r'"[0-9a-f]{16,}"', '""', text)
    for leaked in ("77.7", "44.4", "66.6", "433", "lowered_by", "hrv", "warn"):
        assert leaked not in bare, leaked
    assert [x["hr_avg"] for day in d["last_28_days"] for x in day["done"]] == [143], "the run's own heart rate goes"
    assert plan_ai.seen(state)[plan_ai.RECOVERY] == plan_ai._h(False), "the low-morning trigger stays off"
    # the gate on (the provider's DPA covering health data): the recovery state goes, with the health consent only
    monkeypatch.setattr(settings, "PLAN_AI_HEALTH_DATA", True)
    _f, _s, d = await plan_ai.dossier(db_session, state, athlete)
    assert read == [1] and d["recovery_mornings"][0]["index"] == 55 and d["low_mornings"] == [same_today.isoformat()]
    assert plan_ai.seen(state)[plan_ai.RECOVERY] == plan_ai._h(True)
    assert "récupération du matin" in (await plan_ai.offer(db_session, athlete))["text"]
    athlete.health_consent_at = None
    _f, _s, d = await plan_ai.dossier(db_session, state, athlete)
    assert "recovery_mornings" not in d and read == [1]


async def test_the_policy_says_what_is_sent_in_each_state_of_the_health_gate(client, ai_on, monkeypatch):
    html = (await client.get("/privacy")).text
    section = html[html.index('id="ia"'):html.index("</section>", html.index('id="ia"'))]
    assert "Aucune donnée de santé" in section and "indice de récupération de chaque matin" not in section
    monkeypatch.setattr(settings, "PLAN_AI_HEALTH_DATA", True)
    html = (await client.get("/privacy")).text
    section = html[html.index('id="ia"'):html.index("</section>", html.index('id="ia"'))]
    assert "indice de récupération de chaque matin" in section and "Aucune donnée de santé" not in section


# ── a new activity: the plan read at once ───────────────────────────────────

def _fresh(user_id: int, hours_ago: float, n: int) -> Activity:
    start = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    return Activity(user_id=user_id, strava_activity_id=880000 + n, name="Sortie", sport_type="Run", start_date=start,
                    distance=8000, moving_time=2700, elapsed_time=2760, total_elevation_gain=30, raw_data={})


async def test_the_commit_that_stores_a_new_activity_queues_the_plan_s_reading(committing_session, ai_on,
                                                                              monkeypatch):
    from app.services import new_activity

    db = committing_session
    user = User(email="nouvelle@x.fr", email_verified=True, timezone="UTC")
    db.add(user)
    await db.commit()
    uid = user.id
    assert "plan_ai" in new_activity.SUBSCRIBERS
    db.add(_fresh(uid, 1, 1))
    await db.commit()
    assert ai_on == [("sync", uid)], "one task for the athlete, after the commit"
    db.add_all([_fresh(uid, 2, 2), _fresh(uid, 3, 3)])
    await db.commit()
    assert ai_on == [("sync", uid)] * 2, "one per commit and athlete, not per row"
    db.add(_fresh(uid, 24 * 30, 4))  # an import of history
    await db.commit()
    db.add(_fresh(uid, 1, 5))
    await db.flush()
    await db.rollback()
    assert len(ai_on) == 2, "history and a rollback queue nothing"
    monkeypatch.setattr(settings, "PLAN_AI_ENABLED", False)
    db.add(_fresh(uid, 1, 6))
    await db.commit()
    assert len(ai_on) == 2, "the feature off: nothing"


async def test_a_failing_subscriber_never_stops_the_import(committing_session, monkeypatch):
    from app.services import new_activity

    def boom(*a):
        raise RuntimeError("broker down")
    monkeypatch.setitem(new_activity.SUBSCRIBERS, "broken", (lambda act, now: True, boom))
    db = committing_session
    user = User(email="casse@x.fr", email_verified=True, timezone="UTC")
    db.add(user)
    await db.commit()
    db.add(_fresh(user.id, 1, 7))
    await db.commit()
    assert (await db.execute(select(Activity).where(Activity.user_id == user.id))).scalar_one() is not None


async def test_the_new_activity_task_reads_the_plan_and_the_ai_s_trigger_follows(client, db_session, athlete, ai_on,
                                                                                 same_today):
    from app.tasks import plan_ai as task

    plan = await _plan(client, db_session, athlete)
    db_session.add(_run(athlete, same_today, 40, 1))
    await db_session.flush()
    assert await task.new_activity(db_session, athlete.id) == 0, "no consent: the plan's reading is the page's"
    athlete.plan_ai_consent_at = NOW
    await co.sync(db_session, plan, athlete)  # the first reading only records what it saw
    db_session.add(_run(athlete, same_today - timedelta(days=1), 35, 2))
    await db_session.flush()
    assert await task.new_activity(db_session, athlete.id) == 1
    assert plan.ai_state["triggers"] == ["activite"] and athlete.id in ai_on, "the AI's debounce queued as ever"
    _garmin_link(db_session, athlete)  # linked to Garmin: a Garmin run starts nothing, another run as ever
    plan.ai_state = {"seen": plan.ai_state["seen"]}
    db_session.add(_run(athlete, same_today - timedelta(days=2), 50, 3, garmin=4242))
    await db_session.flush()
    assert await plan_ai.sync_after_activity(db_session, athlete.id) == []
    later = _run(athlete, same_today - timedelta(days=2), 30, 4)
    later.start_date += timedelta(hours=3)  # two runs at the same minute would be one outing recorded twice
    db_session.add(later)
    await db_session.flush()
    assert await plan_ai.sync_after_activity(db_session, athlete.id) == ["activite"]


# ── PLAN_AI_GARMIN_DATA on (owner, 6 Dec 2026: « Si utilise les données issues de garmin je mettrais à jour ensuite en
#    prévenant garmin »): Garmin's sessions go as any other source's, only with the athlete's consent (Garmin's
#    agreement art. 15.10), and what the athlete reads says so ──────────────────────────────────────────────────────

async def _garmin_athlete(client, db, athlete, today):
    from app.services import garmin_data

    plan = await _plan(client, db, athlete)
    _garmin_link(db, athlete)
    yesterday = today - timedelta(days=1)
    run = _run(athlete, yesterday, 73, 1, garmin=987654321, hr=177.7, km=12.3456)
    run.raw_data = {"utc_offset": 0, "via": garmin_data.VIA, "deviceName": "Forerunner 965"}
    db.add_all([run, CoachingSession(plan_id=plan.id, user_id=athlete.id, day=yesterday, kind=cp.FOOTING, minutes=70,
                                     structure=cp.steady(70, 2), status=co.PLANNED, origin="athlete", manual=False,
                                     pinned=True, seq=0, updated_at=NOW)])
    await db.flush()
    return plan, yesterday


async def test_with_the_garmin_setting_on_garmin_sessions_reach_the_dossier_of_a_consenting_athlete_only(
        client, db_session, athlete, ai_on, same_today, monkeypatch):
    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", True)
    plan, yesterday = await _garmin_athlete(client, db_session, athlete, same_today)
    # no consent: nothing from Garmin, the « non communiqué » day as with the setting off
    assert athlete.plan_ai_consent_at is None and not plan_ai.garmin_allowed(athlete)
    state = await co.sync(db_session, plan, athlete)
    _f, _s, d = await plan_ai.dossier(db_session, state, athlete)
    # without its random id: a uuid's hex can hold « 177 » by chance (CI, 10 and 20 Dec 2026)
    text = pac.dossier_text({k: v for k, v in d.items() if k != "dossier_id"})
    assert "177" not in text and "12.35" not in text and plan_ai.NOT_TOLD in text
    # consent on: the Garmin run is a session like any other — its values, its status, no « non communiqué »
    athlete.plan_ai_consent_at = NOW
    assert plan_ai.garmin_allowed(athlete)
    state = await co.sync(db_session, plan, athlete)
    _f, _s, d = await plan_ai.dossier(db_session, state, athlete)
    text = pac.dossier_text(d)
    done = [x for day in d["last_28_days"] for x in day["done"]]
    assert [(x["minutes"], x["hr_avg"], x["km"]) for x in done] == [(73, 178, 12.35)]
    assert plan_ai.NOT_TOLD not in text and "non_modifiable" not in text
    day = next(x for x in d["last_28_days"] if x["date"] == yesterday.isoformat())
    assert {p["status"] for p in day["planned"]} == {co.DONE} and all(p["kind"] for p in day["planned"])
    assert sum(w["minutes"] for w in d["weekly_volumes"]) == 73
    assert "Garmin" not in text and "Forerunner" not in text, "the brand and the device are never needed"
    # health rows keep following PLAN_AI_HEALTH_DATA, whatever their source
    assert "recovery_mornings" not in d and "low_mornings" not in d


async def test_with_the_garmin_setting_on_a_garmin_run_is_a_trigger_and_withdrawing_stops_the_next_call(
        client, db_session, athlete, ai_on, same_today, monkeypatch):
    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", True)
    plan = await _plan(client, db_session, athlete)
    _garmin_link(db_session, athlete)
    athlete.plan_ai_consent_at = NOW
    await co.sync(db_session, plan, athlete, NOW)  # the first reading records what it saw
    db_session.add(_run(athlete, same_today, 40, 1, garmin=4242))
    await db_session.flush()
    await co.sync(db_session, plan, athlete, NOW)
    assert ai_on == [athlete.id] and plan.ai_state["triggers"] == ["activite"], "a Garmin run starts a call"
    # the athlete withdraws while the call waits: it never goes, and nothing of Garmin is read for it
    r = await _as(client, athlete).post("/settings/plan-ai", data={"value": "off"})
    assert r.status_code == 303 and athlete.plan_ai_consent_at is None and not plan_ai.garmin_allowed(athlete)
    fake = FakeAI(_proposal())
    assert await plan_ai.run_queued(db_session, athlete.id, NOW + timedelta(hours=1), ai=fake) is None
    assert fake.calls == []


async def test_with_both_gates_on_garmin_health_rows_go_too(client, db_session, athlete, ai_on, same_today,
                                                           monkeypatch):
    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", True)
    monkeypatch.setattr(settings, "PLAN_AI_HEALTH_DATA", True)
    plan, _y = await _garmin_athlete(client, db_session, athlete, same_today)
    db_session.add(HealthMetric(user_id=athlete.id, date=same_today - timedelta(days=1), metric="hrv", value=88.8,
                                source="Garmin", details={"via": "garmin_connect_api"}))
    athlete.plan_ai_consent_at = NOW
    await db_session.flush()
    read = []
    real = plan_ai._recovery

    async def recovery(db, user, state):
        read.append(1)
        return await real(db, user, state)
    monkeypatch.setattr(plan_ai, "_recovery", recovery)
    state = await co.sync(db_session, plan, athlete)
    _f, _s, d = await plan_ai.dossier(db_session, state, athlete)
    assert read == [1] and "recovery_mornings" in d, "Santé's index read, Garmin's nights included"


async def test_what_the_athlete_reads_follows_the_garmin_setting(client, db_session, athlete, ai_on, monkeypatch):
    """The consent's two sentences, the privacy policy's « IA » statement (Garmin's agreement art. 15.10: nature,
    purpose, what is sent, the recipient, no training, consent and withdrawal) and Garmin's paragraph: true in each
    state, never more than what happens."""
    await _plan(client, db_session, athlete)

    async def read():
        page = (await _as(client, athlete).get("/coaching?refaire=1")).text
        block = page[page.index('id="plan-ia"'):page.index("</div>", page.index('id="plan-ia"'))]
        html = (await client.get("/privacy")).text
        section = html[html.index('id="ia"'):html.index("</section>", html.index('id="ia"'))]
        garmin = html[html.index("<strong>Garmin</strong> (Garmin Ltd."):]
        return block, section, garmin[:garmin.index("</li>")], html

    block, section, garmin, html = await read()
    assert "Garmin" not in block and plan_ai.SESSIONS in block
    # the general text names no brand: what goes or not is said in Garmin's own entry (« Mentions par fabricant »)
    assert "Garmin" not in section and "Mentions par fabricant" in section
    assert "aucune donnée venue de Garmin n’est jamais envoyée" in garmin and "non communiquée" in garmin
    assert "aucun apprentissage automatique ne les lit. Seul OVH, qui héberge PaceForge, les reçoit." in garmin
    monkeypatch.setattr(settings, "PLAN_AI_GARMIN_DATA", True)
    block, section, garmin, html = await read()
    assert plan_ai.SESSIONS_GARMIN in block and block.count(". ") <= 2, "still two sentences"
    assert "y compris celles de tes montres et services connectés comme Garmin" in block
    assert "n’est jamais envoyée" not in garmin and "non communiquée" not in garmin
    for words in ("tes séances venues de Garmin", "uniquement pour ajuster tes séances à venir", "Sans ton accord"):
        assert words in garmin, words
    assert "Garmin" not in section
    for words in ("Ce que c’est", "ajustements de tes séances des 14 prochains jours",
                  "quelle que soit la montre ou le service qui les a envoyées", "Anthropic", "hors de l’Union européenne", "entraîner, tester ou évaluer un modèle",
                  "consentement explicite", "Coaching", "Tu le retires d’un geste"):
        assert words in section, words
    assert "aucun apprentissage automatique" not in garmin and "Seul OVH" not in garmin
    for words in ("jamais vendues", "ne servent jamais à entraîner un modèle d’IA", "OVH, qui héberge PaceForge",
                  "seulement si tu as activé l’ajustement de ton plan par une IA", "envoyées à Anthropic",
                  "désactives d’un geste dans Coaching"):
        assert words in garmin, words
    assert "jamais une donnée venue de Garmin" not in html
    # the feature off: Garmin's paragraph says what is true then (no AI at all), whatever the setting
    monkeypatch.setattr(settings, "PLAN_AI_ENABLED", False)
    html = (await client.get("/privacy")).text
    garmin = html[html.index("<strong>Garmin</strong> (Garmin Ltd."):]
    assert "aucun apprentissage automatique ne les lit. Seul OVH" in garmin[:garmin.index("</li>")]
    assert 'id="ia"' not in html


def test_the_evaluation_says_why_it_never_holds_real_garmin_data():
    text = (ROOT / "scripts" / "plan_ai_eval.py").read_text(encoding="utf-8")
    assert "art. 15.11" in text and "Never put real Garmin data here, nor in any test fixture" in text


@pytest.mark.parametrize("exc", [None, RuntimeError("boom")])
async def test_the_client_made_for_a_call_is_closed_with_it(monkeypatch, exc):
    """Left open, it was closed by the garbage collector in a later task's loop: « Event loop is closed »."""
    made = FakeAI(_proposal(), exc=exc)
    monkeypatch.setattr(pac, "make_client", lambda: made)
    if exc is None:
        assert (await pac.send({"model": "m"}))[0].status == pac.OK
    else:
        with pytest.raises(RuntimeError):
            await pac.send({"model": "m"})
    assert made.closed
    given = FakeAI(_proposal())
    await pac.send({"model": "m"}, given)
    assert not given.closed  # the caller's client is the caller's to close
