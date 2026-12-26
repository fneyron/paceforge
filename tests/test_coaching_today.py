"""Today's session outside Coaching (owner, 2026-12-20): one line under Santé's rings that opens Coaching at that
day (services/coaching_today), and the race page without its taper chart once a Coaching plan prepares the race
(race_prep.without_taper)."""
from datetime import timedelta

from sqlalchemy import select

from app.models.coaching import CoachingSession
from app.models.health import HealthMetric
from app.services import coaching_today as ct
from app.services.race_prep import without_taper
from tests.test_coaching import _as, _plan, _rows, _run, people  # noqa: F401
from tests.test_coaching_goal import _race, clock  # noqa: F401


async def test_no_plan_no_line(people, db_session, clock):
    assert await ct.today_session(db_session, people.athlete.id, clock.day) is None


async def test_today_session_or_the_next_one(client, people, db_session, clock):
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    rows = [r for r in await _rows(db_session, athlete) if r.day >= clock.day and r.status == "planned"]
    first = rows[0]
    t = await ct.today_session(db_session, athlete.id, clock.day)
    assert t is not None and t.day == first.day.isoformat() and t.href == f"/coaching?d={first.day.isoformat()}#seance-{first.id}"
    if first.day == clock.day:
        assert not t.rest and t.text.startswith("Aujourd'hui : ")
    else:
        assert t.rest and t.text.startswith("Repos aujourd'hui · ")
    # a session today, done: named, marked done
    db_session.add(CoachingSession(plan_id=first.plan_id, user_id=athlete.id, day=clock.day, kind="footing",
                                   minutes=45, status="done"))
    await db_session.flush()
    for r in rows:
        if r.day == clock.day:
            r.status = "missed"
    await db_session.flush()
    t = await ct.today_session(db_session, athlete.id, clock.day)
    assert t.text == "Aujourd'hui : Footing 45 min" and t.done and not t.rest
    done = (await db_session.scalars(select(CoachingSession).where(CoachingSession.day == clock.day,
                                                                   CoachingSession.status == "done"))).one()
    assert t.href.endswith(f"#seance-{done.id}"), "ticked without a watch: Coaching, the session open"
    run = _run(athlete, clock.day, 45, 1)
    db_session.add(run)
    await db_session.flush()
    done.activity_id = run.id
    await db_session.flush()
    assert (await ct.today_session(db_session, athlete.id, clock.day)).href == f"/activity/{run.id}", "the run's page"


async def test_the_line_under_santes_rings(client, people, db_session, clock):
    athlete = people.athlete
    for i in range(20):
        db_session.add(HealthMetric(user_id=athlete.id, date=clock.day - timedelta(days=i), metric="hr_night",
                                    value=50, source="COROS", details={}))
    await db_session.flush()
    page = (await _as(client, athlete).get("/sante")).text
    assert "data-today-line" not in page, "no plan: no line"
    await _plan(client, db_session, athlete)
    page = (await client.get("/sante")).text
    assert "data-today-line" in page and 'href="/coaching?d=' in page


async def test_the_tiles_of_the_day(client, people, db_session, clock):
    """Santé's tiles (owner, 2026-12-25): the session with its drawing, the next race's days; none without its
    subject, and no past outing named (tests/test_sante_v43)."""
    from app.models.route import Route
    from app.services import sante_now

    athlete = people.athlete
    assert await sante_now.tiles(db_session, athlete, clock.day, True) == []
    for i in range(20):
        db_session.add(HealthMetric(user_id=athlete.id, date=clock.day - timedelta(days=i), metric="hr_night",
                                    value=50, source="COROS", details={}))
    await _as(client, athlete).get("/sante")
    await _plan(client, db_session, athlete)
    for name, days in (("Trail des Crêtes", 54), ("Course passée", -3), ("Ultra lointain", 200)):
        db_session.add(Route(user_id=athlete.id, name=name, course_json={}, total_distance_km=42,
                             total_elevation_gain=2100, total_elevation_loss=2100, sport_type="trail",
                             race_date=(clock.day + timedelta(days=days)).isoformat()))
    await db_session.flush()
    tiles = {t["key"]: t for t in await sante_now.tiles(db_session, athlete, clock.day, True)}
    assert list(tiles) == ["session", "race"]
    assert tiles["session"]["graph"]["blocks"] and tiles["session"]["href"].startswith(("/coaching?d=", "/activity/"))
    assert tiles["race"]["value"] == "J-54" and tiles["race"]["sub"] == "Trail des Crêtes"
    assert [t["key"] for t in await sante_now.tiles(db_session, athlete, clock.day, False)] == ["race"]
    page = (await client.get("/sante")).text
    assert page.count('class="pf-now-tile') == 2 and "J-54" in page and 'class="pf-now is-n2"' in page


def test_without_taper():
    prep = {"k": -20, "taper": {"cols": []}, "nights": None, "food": None, "hot": None, "bank": False, "eve": None,
            "title": "Affûtage · J-20"}
    assert without_taper(prep, None) is prep
    assert without_taper(prep, {"href": "/coaching?refaire=1", "label": "Préparer"}) is prep, "no plan: kept"
    assert without_taper(prep, {"href": "/coaching", "label": "Plan", "planned": True}) is None, "nothing left"
    kept = without_taper(dict(prep, k=-5, bank=True), {"planned": True})
    assert kept["taper"] is None and kept["title"].startswith("Avant la course") and "Affûtage" not in kept["title"]


async def test_the_race_page_drops_its_taper_for_the_plan(client, people, db_session, clock):
    athlete = people.athlete
    goal = await _race(db_session, athlete, clock.day + timedelta(days=20))
    _as(client, athlete)
    before = (await client.get(f"/simulator/routes/{goal.id}")).text
    assert "Affûtage" in before, "no plan: the page's own taper"
    await _plan(client, db_session, athlete, goal=str(goal.id))
    after = (await client.get(f"/simulator/routes/{goal.id}")).text
    assert "Affûtage" not in after and "Plan de coaching · semaine" in after


async def test_the_phone_reads_the_weeks_sessions(client, people, db_session, clock):
    athlete = people.athlete
    body = (await _as(client, athlete).get("/coaching/rappels")).json()
    assert body["v"] == 1 and body["sessions"] == [], "no plan: nothing to remind of"
    await _plan(client, db_session, athlete)
    body = (await client.get("/coaching/rappels")).json()
    days = [s["day"] for s in body["sessions"]]
    assert days and days == sorted(set(days))
    assert all(clock.day.isoformat() <= d < (clock.day + timedelta(days=7)).isoformat() for d in days)
    first = body["sessions"][0]
    assert first["href"] == f"/coaching?d={first['day']}#seance-du-jour" and set(first) == {"day", "name", "href", "done", "felt"}
    assert first["done"] is False and first["felt"] is False


async def test_the_widget_reads_the_rings_and_the_day(client, people, db_session, clock):
    from datetime import datetime, timezone

    from app.services.health_consent import HEALTH_CONSENT_VERSION
    athlete = people.athlete
    w = (await _as(client, athlete).get("/coaching/rappels")).json()["widget"]
    assert w["dials"] == [] and w["today"] == "", "no consent, no plan: nothing"
    athlete.health_consent_at = datetime.now(timezone.utc)
    athlete.health_consent_version = HEALTH_CONSENT_VERSION
    for i in range(20):
        db_session.add(HealthMetric(user_id=athlete.id, date=clock.day - timedelta(days=i), metric="hr_night",
                                    value=50, source="COROS", details={}))
    await db_session.flush()
    await _plan(client, db_session, athlete)
    w = (await client.get("/coaching/rappels")).json()["widget"]
    assert len(w["dials"]) == 3, w
    assert all(0 <= d["fill"] <= 1 and d["value"] for d in w["dials"])
    assert w["today"].startswith(("Aujourd'hui : ", "Repos aujourd'hui"))


async def test_a_missed_session_is_not_a_rest_day(client, people, db_session, clock):
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    plan_id = (await _rows(db_session, athlete))[0].plan_id
    for r in await _rows(db_session, athlete):
        if r.day == clock.day:
            r.status = "cancelled"
    db_session.add(CoachingSession(plan_id=plan_id, user_id=athlete.id, day=clock.day, kind="footing",
                                   minutes=45, status="missed"))
    await db_session.flush()
    t = await ct.today_session(db_session, athlete.id, clock.day)
    assert t.text == "Aujourd'hui : Footing 45 min · pas faite" and t.missed and not t.rest and not t.done


async def test_no_line_without_coaching(client, people, db_session, clock, monkeypatch):
    athlete = people.athlete
    await _plan(client, db_session, athlete)
    monkeypatch.setattr("app.routers.sante.coaching_for", lambda user: False)
    page = (await _as(client, athlete).get("/sante")).text
    assert "data-today-line" not in page, "Coaching closed to this account: no link to a 404"
