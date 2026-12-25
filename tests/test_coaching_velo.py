"""Coaching › « Le vélo » (docs/coaching.md): a cycling plan — its sessions, volumes, race and rides —, a ride added
to a running plan, and a ride's targets in watts."""
from datetime import date, timedelta

from httpx import AsyncClient
from sqlalchemy import select

from app.models.coaching import CoachingPlan
from app.services import coaching as co
from app.services import coaching_plan as cp
from app.services import coaching_screen as cs
from app.services import coaching_view as cv
from tests.test_coaching import HTMX, _as, _rows, _run, beta, people  # noqa: F401 (fixtures)
from tests.test_coaching_race import typed_goal

NB, NNB = "\u00a0", "\u202f"
MONDAY = date(2027, 3, 1)


def _inputs(sport: str, goal: cp.Goal = cp.Goal(), base: int = 240) -> cp.Inputs:
    return cp.Inputs((1, 3, 5, 6), 6, base, MONDAY, goal, intent=cp.COURSE if goal.race_day else cp.PROGRESSER,
                     level=cp.REGULIER, sport=sport)


def test_a_cycling_plan_writes_rides_with_the_cycling_sessions():
    race = cp.Goal(MONDAY + timedelta(weeks=16, days=6), 300.0, False, None, "Cyclosportive", "objectif", None, 140.0)
    weeks = cp.build(_inputs(cp.BIKE, race), MONDAY)
    sessions = [s for w in weeks for s in w.sessions]
    assert sessions and all(cp.is_bike(s.structure) for s in sessions)
    keys = {s.structure.get("key") for s in sessions if s.structure.get("key")}
    assert keys and keys <= set(cp.BIKE_TEMPLATES), keys  # never a runner's fartlek or VMA
    assert {"v_seuil", "v_pma"} <= keys
    names = {cp.title(s.kind, s.structure) for s in sessions}
    assert "Endurance vélo" in names or "Récup vélo" in names
    assert "Sortie longue vélo" in names and "Footing" not in names
    # never a climb target: a cycling race is no trail
    assert not any(s.structure.get("climb") for s in sessions)
    # its own ceiling and long ride: higher than running's for the same race time
    assert cp.ceiling(race, 240, cp.BIKE) == 180 + 0.8 * 300 > cp.ceiling(race, 240)
    assert cp.long_cap(race, cp.BIKE) == 240 > cp.long_cap(race)
    # the same answers on foot: the running plan as it always was (no sport in its structures)
    run = [s for w in cp.build(_inputs(cp.RUN, race), MONDAY) for s in w.sessions]
    assert not any("sport" in s.structure for s in run) and not any(cp.is_bike(s.structure) for s in run)


def test_a_ride_keeps_its_sport_when_its_kind_changes():
    ride = cp.default_structure(cp.QUALITY, 60, cp.BIKE)
    assert ride["sport"] == cp.BIKE and ride["key"] == "v_seuil"
    assert cp.title(cp.QUALITY, ride) == "Séance vélo" and cp.title(cp.HILLS, cp.default_structure(
        cp.HILLS, 60, cp.BIKE)) == "Montées vélo"
    assert cp.keep_sport(ride, cp.steady(40, 2))["sport"] == cp.BIKE
    assert "sport" not in cp.keep_sport(cp.steady(40, 2), cp.steady(30, 1))
    assert cp.sport_of({}, cp.BIKE) == cp.BIKE and cp.sport_of({"sport": cp.RUN}, cp.BIKE) == cp.RUN


def test_a_rides_target_is_in_watts_from_the_ftp_never_a_pace():
    _k, _m, seuil = cp.quality_session("v_seuil", 3)
    t = cv.target(cp.QUALITY, seuil, ftp=250)
    assert [v["unit"] for v in t["vals"]] == ["W"] and t["vals"][0]["value"] == "230–260"
    easy = cp.with_sport(cp.steady(90, 2), cp.BIKE)
    assert cv.target(cp.FOOTING, easy, ftp=250)["vals"][0]["value"] == "140–190"
    assert "W" in cv.target_line(cv.target(cp.FOOTING, easy, ftp=250))
    assert cv.power_range(1, 250) == "140" and cv.power_range(4, None) is None
    # a ride without an FTP: no number, the feel
    assert not (cv.target(cp.FOOTING, easy) or {}).get("vals")
    lines = cs.plan_lines(type("R", (), {"structure": seuil, "kind": cp.QUALITY, "minutes": 55})(), ftp=250)
    effort = next(x for x in lines["lines"] if x.get("effort"))
    assert any("W" in t for t in effort["targets"]) and not any("/km" in t for t in effort["targets"])


def test_a_cycling_race_without_a_time_is_guessed_at_25_kmh():
    goal = typed_goal("Étape du Tour", MONDAY + timedelta(weeks=10), 100.0, None, sport=cp.BIKE)
    assert goal.race_minutes == 240 and not goal.trail and goal.time_kind == co.ROUGH
    assert co.bike_expected_s(100, 1000) == 5 * 3600
    aimed = typed_goal("Étape du Tour", MONDAY + timedelta(weeks=10), 100.0, 3 * 3600, sport=cp.BIKE)
    assert aimed.race_minutes == 180 and aimed.time_kind == co.OBJECTIVE


async def test_the_athlete_makes_a_cycling_plan_that_reads_their_rides(client: AsyncClient, people, beta,
                                                                       db_session, same_today):
    athlete = people.athlete
    _as(client, athlete)
    page = (await client.get("/coaching")).text
    assert 'name="sport" value="velo"' in page and "Vélo" in page
    db_session.add(_run(athlete, same_today - timedelta(days=1), 90, 1, sport="Ride", name="Col"))
    await db_session.flush()
    r = await client.post("/coaching/plan", data={"sport": "velo", "intent": "progresser", "goal": "none",
                                                  "days": ["1", "3", "5", "6"], "long_day": "6", "base": "240"})
    assert r.status_code == 303, r.text
    plan = (await db_session.execute(select(CoachingPlan).where(CoachingPlan.user_id == athlete.id))).scalar_one()
    assert plan.sport == cp.BIKE
    rows = await _rows(db_session, athlete)
    assert rows and all(co.row_sport(x, plan) == cp.BIKE for x in rows)
    state = await co.sync(db_session, plan, athlete)
    assert [s.sport for s in state.runs] == ["Ride"]  # its rides, not runs
    # the calendar shows the rides' names
    assert "vélo" in (await client.get("/coaching", headers=HTMX)).text.lower()


async def test_a_ride_added_to_a_running_plan_takes_the_ride_and_stays_out_of_its_weeks(
        client: AsyncClient, people, beta, db_session, same_today):
    athlete = people.athlete
    _as(client, athlete)
    r = await client.post("/coaching/plan", data={"goal": "none", "days": ["1", "3", "5", "6"], "long_day": "6",
                                                  "base": "180"})
    assert r.status_code == 303
    plan = (await db_session.execute(select(CoachingPlan).where(CoachingPlan.user_id == athlete.id))).scalar_one()
    assert co.plan_sport(plan) == cp.RUN
    built = {"kind": "sortie_longue", "sport": "velo", "name": "Vélo du dimanche", "warm": "0", "cool": "0",
             "pause": "0", "reps_1": "1", "effort_1": "3600", "recup_1": "0", "level_1": "2",
             "day": same_today.isoformat()}
    r = await client.post("/coaching/sessions/build", data=built, headers=HTMX)
    assert r.status_code == 200, r.text
    rows = await _rows(db_session, athlete)
    ride_row = next(x for x in rows if (x.structure or {}).get("name") == "Vélo du dimanche")
    assert co.row_sport(ride_row, plan) == cp.BIKE
    assert ride_row not in co.own_rows(plan, await _rows(db_session, athlete))
    # today's ride ticks it, today's run never does
    db_session.add(_run(athlete, same_today, 62, 2, sport="Ride", name="Sortie vélo"))
    db_session.add(_run(athlete, same_today, 30, 3, sport="Run", name="Footing"))
    await db_session.flush()
    state = await co.sync(db_session, plan, athlete)
    ride_row = next(x for x in state.rows if x.id == ride_row.id)
    assert ride_row.status == co.DONE
    assert ride_row.activity_id in {s.id for s in state.others}
    assert ride_row.activity_id not in {s.id for s in state.runs}
