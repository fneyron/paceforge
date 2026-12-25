"""Coaching › « Nouvelle course » (docs/coaching.md › « Une course ajoutée depuis le plan »): the race typed on the
start screen is a race of « Mes courses » (a Route without its GPX, services/plain_race), aimed at by the plan — one
race, seen at both places. The plan runs on the time aimed at, else on race_prep.expected_s's rough guess. The races kept
on the plan alone before 25 Dec 2026 are moved by a migration."""
import re
from datetime import date, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy import select

from app.dependencies import get_current_user
from app.models.coaching import CoachingLink, CoachingPlan
from app.models.route import Route
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import race_prep as rp
from app.services import sante_training
from tests.test_coaching import HTMX, _as, _rows, beta, people  # noqa: F401
from tests.test_coaching_goal import _race

TODAY = date(2026, 11, 22)  # a Sunday: the day the owner asked for it
ANNECY = date(2027, 4, 24)  # a Saturday
NAME = "10 km du lac d’Annecy"
NBSP = " "


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        day = TODAY

    async def today(*a, **k):
        return Clock.day
    monkeypatch.setattr(sante_training, "athlete_today", today)
    return Clock


def _story(**more) -> dict:
    """The owner's story: a new account, « 10 km du lac d’Annecy » on 24 April 2027, 10 km, no GPX file, two days."""
    return {"goal": "new", "race_name": NAME, "race_date": ANNECY.isoformat(), "race_km": "10", "race_h": "",
            "race_min": "", "days": ["1", "6"], "long_day": "6", "base": "120", **more}


async def _plan_of(db, user) -> CoachingPlan:
    return (await db.execute(select(CoachingPlan).where(CoachingPlan.user_id == user.id)
                             .execution_options(populate_existing=True))).scalar_one()


# ── what is typed (pure) ────────────────────────────────────────────────────

def _typed(**more) -> dict:
    return {"race_name": NAME, "race_date": ANNECY.isoformat(), "race_km": "10", **more}


def typed_goal(name: str, day: date, km: float, target_s: int | None, sport: str = cp.RUN) -> cp.Goal:
    """The goal a race typed on the start screen gives."""
    race = co.new_race(1, {"race_name": name, "race_date": day.isoformat(), "race_km": str(km)}, sport, day)
    race.target_time_s = target_s
    return co.goal_of(race)


def test_a_race_needs_a_name_a_date_to_come_and_a_distance_and_takes_an_optional_time():
    race = co.new_race(1, _typed(race_name=" 10 km  du lac "), cp.RUN, TODAY)
    assert (race.name, race.race_date, race.total_distance_km, race.target_time_s, race.sport_type) == (
        "10 km du lac", ANNECY.isoformat(), 10.0, None, "road"), "the road without an answer (a screen opened before)"
    assert co.new_race(1, _typed(race_km="21,1", race_h="1", race_min="45"), cp.RUN, TODAY).target_time_s == 105 * 60
    trail = co.new_race(1, _typed(race_type="trail", race_climb="800"), cp.RUN, TODAY)
    assert (trail.sport_type, trail.total_elevation_gain) == ("trail", 800)
    assert co.new_race(1, _typed(race_type="road", race_climb="800"), cp.RUN, TODAY).total_elevation_gain == 0, "hidden"
    assert co.new_race(1, _typed(race_type="trail"), cp.BIKE, TODAY).sport_type == "velo", "a cycling plan's race"
    for change, said in (({"race_name": ""}, "nom"), ({"race_date": ""}, "date"),
                         ({"race_date": (TODAY - timedelta(days=1)).isoformat()}, "à venir"), ({"race_km": ""}, "distance"),
                         ({"race_h": "1", "race_min": "75"}, "heures et minutes"), ({"race_min": "5"}, "10 minutes")):
        with pytest.raises(co.Invalid, match=said):
            co.new_race(1, _typed(**change), cp.RUN, TODAY)


def test_the_plan_runs_on_the_time_aimed_at_else_on_the_rough_guess_of_the_race_page():
    race = co.new_race(1, _typed(), cp.RUN, TODAY)
    rough = co.goal_of(race)
    assert rough.race_day == ANNECY and rough.name == NAME
    assert rough.time_kind == co.ROUGH and not rough.trail and rough.climb_rate is None, "no D+ known: no climb"
    assert rough.race_minutes == rp.expected_s(race) / 60 == pytest.approx(54.5, abs=0.1), "race_prep's 11 km/h"
    aimed = co.goal_of(co.new_race(1, _typed(race_min="52"), cp.RUN, TODAY))
    assert (aimed.race_minutes, aimed.time_kind) == (52, co.OBJECTIVE)


async def _races(db, user) -> list[Route]:
    return list((await db.execute(select(Route).where(Route.user_id == user.id).order_by(Route.id)
                                  .execution_options(populate_existing=True))).scalars())


# ── the owner's story, end to end ───────────────────────────────────────────

async def test_a_new_account_adds_its_race_without_a_file_and_gets_a_plan_to_it(client, people, beta, db_session,
                                                                                 clock):
    athlete = people.athlete
    _as(client, athlete)
    page = (await client.get("/coaching")).text
    assert "Nouvelle course" in page and 'name="race_name"' in page and 'name="race_km"' in page
    assert 'type="date"' in page and f'min="{TODAY.isoformat()}"' in page
    # the week drawn as the race is typed (nothing written)
    pv = await client.get("/coaching/apercu", params=_story(), headers=HTMX)
    assert pv.status_code == 200 and "Ta première semaine" not in pv.text and "pf-coach-bar-s" in pv.text
    assert await db_session.scalar(select(CoachingPlan.id)) is None and not await _races(db_session, athlete)
    missing = await client.get("/coaching/apercu", params=_story(race_name=""), headers=HTMX)
    assert missing.status_code == 200 and "Donne un nom à ta course." in missing.text
    assert "is-error" not in missing.text, "a race still being typed is not a mistake"
    wrong = await client.get("/coaching/apercu", params=_story(race_date="2020-01-01"), headers=HTMX)
    assert "is-error" in wrong.text
    # made
    r = await client.post("/coaching/plan", data=_story())
    assert r.status_code == 303 and r.headers["location"] == "/coaching"
    plan = await _plan_of(db_session, athlete)
    [kept] = await _races(db_session, athlete)
    assert plan.route_id == kept.id and plan.race_name is None
    assert (kept.name, kept.race_date, kept.total_distance_km, kept.sport_type) == (NAME, ANNECY.isoformat(), 10.0, "road")
    # the same race in « Mes courses », and its page says the plan prepares it
    assert f"/simulator/routes/{kept.id}" in (await client.get("/simulator")).text
    assert (await client.get("/simulator")).text.count("Objectif de mon plan</span>") == 1, "marked as the plan's"
    assert "Plan de coaching · semaine 1" in (await client.get(f"/simulator/routes/{kept.id}")).text
    rows = await _rows(db_session, athlete)
    race = [r for r in rows if r.kind == cp.RACE]
    assert [(r.day, r.minutes, r.structure["text"]) for r in race] == [(ANNECY, 55, NAME)]
    assert max(r.day for r in rows) == ANNECY and {r.day.weekday() for r in rows if r.kind != cp.RACE} <= {1, 6}
    # the header: the race, its countdown, its time, a link to its page
    page = (await client.get("/coaching")).text
    goal = re.search(r'<h2 class="pf-coach-goal" id="coach-road-h">(.*?)</h2>', page, re.S).group(1)
    assert NAME.replace("’", "&#39;") in goal or NAME in goal
    assert '<span class="sr-only">Environ </span>55 min' in goal and f"/simulator/routes/{kept.id}" in page
    day = (await client.get(f"/coaching?d={ANNECY.isoformat()}")).text
    assert "Course" in day


async def test_the_same_form_sent_twice_makes_one_race(client, people, beta, db_session, clock):
    _as(client, people.athlete)
    for _ in range(2):
        assert (await client.post("/coaching/plan", data=_story())).status_code == 303
    assert len(await _races(db_session, people.athlete)) == 1


async def test_a_race_deleted_from_mes_courses_leaves_the_plan(client, people, beta, db_session, clock):
    _as(client, people.athlete)
    await client.post("/coaching/plan", data=_story())
    [kept] = await _races(db_session, people.athlete)
    await client.delete(f"/api/simulator/routes/{kept.id}")
    page = (await client.get("/coaching")).text
    assert "n’est plus dans tes courses" in page or "n&#39;est plus dans tes courses" in page


async def test_the_race_day_shows_in_the_feed_and_on_the_followers_page(client, people, beta, db_session, clock):
    athlete, coach = people.athlete, people.coach
    _as(client, athlete)
    await client.post("/coaching/plan", data=_story(race_h="0", race_min="52"))
    plan = await _plan_of(db_session, athlete)
    [kept] = await _races(db_session, athlete)
    assert plan.route_id == kept.id and kept.target_time_s == 52 * 60
    client._transport.app.dependency_overrides.pop(get_current_user)
    feed = (await client.get(f"/coaching/cal/{plan.feed_token}.ics")).text
    event = feed.split("DTSTART;VALUE=DATE:20270424")[1].split("END:VEVENT")[0]
    assert "SUMMARY:Course 52 min" in event and "10 km du lac d’Annecy" in event
    db_session.add(CoachingLink(athlete_id=athlete.id, coach_id=coach.id))
    await db_session.flush()
    _as(client, coach)
    page = (await client.get(f"/coaching/athletes/{athlete.id}")).text
    assert "10 km du lac d" in page and '<span class="sr-only">Temps visé </span>52 min' in page and "/simulator/routes/" not in page, "the race's page is the athlete's own"


async def test_a_course_imported_later_is_offered_by_refaire_le_plan(client, people, beta, db_session, clock):
    athlete = people.athlete
    _as(client, athlete)
    await client.post("/coaching/plan", data=_story())
    redo = (await client.get("/coaching?refaire=1&objectif=1")).text
    [first] = await _races(db_session, athlete)
    assert re.search(rf'value="{first.id}" checked>.*?10 km du lac d', redo, re.S), "its own race, chosen again"
    route = await _race(db_session, athlete, ANNECY, course=False, name="10 km du lac d’Annecy (parcours)",
                        sport="road")
    redo = (await client.get("/coaching?refaire=1&objectif=1")).text
    assert f'value="{route.id}"' in redo and f'value="{first.id}"' in redo
    r = await client.post("/coaching/plan", data={"goal": str(route.id), "days": ["1", "6"], "long_day": "6",
                                                  "base": "120"})
    assert r.status_code == 303
    plan = await _plan_of(db_session, athlete)
    assert plan.route_id == route.id
    race = [r for r in await _rows(db_session, athlete) if r.kind == cp.RACE]
    assert len(race) == 1 and race[0].structure["text"] == route.name


async def test_a_refused_race_answers_200_with_what_was_typed(client, people, beta, db_session, clock):
    athlete = people.athlete
    _as(client, athlete)
    r = await client.post("/coaching/plan", data=_story(race_km="", race_name="Mon 10 km"))
    assert r.status_code == 200 and "Indique la distance de ta course, en km." in r.text
    assert 'value="Mon 10 km"' in r.text and 'value="new" id="coach-goal-new" checked' in r.text
    assert await db_session.scalar(select(CoachingPlan.id)) is None
    assert not await _races(db_session, athlete), "nothing stored"


async def test_once_its_day_is_behind_the_plan_goes_on_without_it(client, people, beta, db_session, clock):
    athlete = people.athlete
    _as(client, athlete)
    await client.post("/coaching/plan", data=_story(race_date=(TODAY + timedelta(days=20)).isoformat()))
    clock.day = TODAY + timedelta(days=23)
    page = (await client.get("/coaching")).text
    plan = await _plan_of(db_session, athlete)
    assert plan.route_id is None and plan.goal_state["ended"] == co.PASSED
    assert "10 km du lac d" in page and "le plan continue sans course" in page


# ── the races kept on the plan before ───────────────────────────────────────

def test_the_races_kept_on_a_plan_move_to_mes_courses():
    from tests.test_sleep_need_migrations import _load, _run

    move = _load("f8b0c2d4e6a7_plan_races_are_routes")
    eng = sa.create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(sa.text("CREATE TABLE coaching_plans (id INTEGER PRIMARY KEY, user_id INTEGER, route_id INTEGER, sport"
                          " VARCHAR, race_name VARCHAR, race_date DATE, race_km FLOAT, race_target_s INTEGER)"))
        c.execute(sa.text("CREATE TABLE routes (id INTEGER PRIMARY KEY, user_id INTEGER, name VARCHAR, race_date VARCHAR,"
                          " sport_type VARCHAR, total_distance_km FLOAT, total_elevation_gain FLOAT,"
                          " total_elevation_loss FLOAT, target_time_s INTEGER, params_json JSON)"))
        c.execute(sa.text("INSERT INTO routes (id, user_id, name, race_date, sport_type, total_distance_km) VALUES"
                          " (5, 2, 'Le GPX', '2027-04-24', 'trail', 10.2), (6, 2, 'Une autre', '2027-04-24', 'trail', 42)"))
        c.execute(sa.text("INSERT INTO coaching_plans VALUES"
                          " (1, 1, NULL, NULL, '10km de Stellu', '2027-04-24', 10, 3120),"  # alone on its plan
                          " (2, 2, NULL, NULL, '10 km', '2027-04-24', 10, NULL),"  # also made in « Mes courses »
                          " (3, 3, NULL, 'velo', 'La cyclo', '2027-05-01', 120, NULL),"
                          " (4, 4, NULL, NULL, NULL, NULL, NULL, NULL)"))  # no race
        for _ in range(2):  # a second run changes nothing
            _run(c, move.upgrade)
        plans = {r.id: r for r in c.execute(sa.text("SELECT * FROM coaching_plans"))}
        routes = {r.id: r for r in c.execute(sa.text("SELECT * FROM routes"))}
        assert len(routes) == 4 and all(p.race_name is None and p.race_date is None for p in plans.values())
        stellu = routes[plans[1].route_id]
        assert (stellu.user_id, stellu.name, stellu.race_date, stellu.sport_type, stellu.total_distance_km,
                stellu.target_time_s) == (1, "10km de Stellu", "2027-04-24", "road", 10, 3120)
        assert plans[2].route_id == 5 and plans[4].route_id is None
        assert (routes[plans[3].route_id].sport_type, routes[plans[3].route_id].params_json) == ("velo", None)
