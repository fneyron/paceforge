"""« Nouvelle course » without a GPX (services/plain_race, docs/page-de-course.md › « Une course sans GPX »)."""
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models.activity import Activity
from app.models.route import Route, RouteCheckpoint
from app.services import coaching as co
from app.services import coaching_events as ce
from app.services import coaching_plan as cp
from app.services import plain_race as pr
from app.services import race_prep as rp
from tests.test_cycling_flag import as_user  # noqa: F401 - the fixture

TODAY = date(2026, 12, 24)
FORM = {"sport": "trail", "name": "  Trail   du Lac ", "race_date": "2027-06-12", "km": "42,5", "climb": "1 800"}


def day(n: int) -> str:
    return (datetime.now(UTC).date() + timedelta(days=n)).isoformat()


def gpx(wpt: str = "") -> bytes:
    pts = "".join(f'<trkpt lat="{45.9 + i * 0.0009:.5f}" lon="6.1"><ele>{500 + i}</ele></trkpt>' for i in range(200))
    return (f'<?xml version="1.0"?><gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">{wpt}'
            f"<trk><name>Trace</name><trkseg>{pts}</trkseg></trk></gpx>").encode()


def test_the_form_reads_what_is_typed():
    assert pr.clean(FORM, TODAY) == {"sport_type": "trail", "name": "Trail du Lac", "race_date": "2027-06-12",
                                     "total_distance_km": 42.5, "total_elevation_gain": 1800.0}
    assert pr.clean({**FORM, "sport": "road"}, TODAY)["total_elevation_gain"] == 0  # its field is hidden
    tri = pr.clean({**FORM, "sport": "tri", "tri_format": "L", "km": ""}, TODAY)
    assert tri["total_distance_km"] == 103 and tri["params_json"] == {"legs": [3, 80, 20]}


@pytest.mark.parametrize("change", [{"name": " "}, {"race_date": ""}, {"race_date": "2026-12-23"}, {"race_date": "2036-01-01"},
                                    {"km": ""}, {"km": "0"}, {"km": "nan"}, {"km": "inf"}, {"climb": "x"}, {"climb": "nan"},
                                    {"climb": "inf"}, {"sport": "tri", "tri_format": "Z"}])
def test_the_form_says_what_is_missing(change):
    with pytest.raises(pr.Invalid):
        pr.clean({**FORM, **change}, TODAY)


def test_a_day_already_stored_may_be_behind():
    assert pr.clean({**FORM, "race_date": "2026-05-01"}, TODAY, kept_day="2026-05-01")["race_date"] == "2026-05-01"


def test_the_time_aimed_at():
    assert pr.clean_target("", "") is None and pr.clean_target("5", "") == 18000 and pr.clean_target("", "45") == 2700
    for h, m in (("a", ""), ("1", "75"), ("0", "5"), ("999", "")):
        with pytest.raises(pr.Invalid):
            pr.clean_target(h, m)


async def _create(client, **fields) -> str:
    r = await client.post("/partials/simulator/course", data={"name": "Ma course", "race_date": day(60), "km": "42", **fields})
    assert r.status_code == 204, r.text
    return r.headers["HX-Redirect"]


@pytest.mark.parametrize(("sport", "word"), [("trail", "Ajouter le GPX"), ("road", "Ajouter le GPX"),
                                             ("velo", "Ajouter le GPX"), ("tri", "Natation")])
async def test_each_sport_is_made_shown_listed_and_deleted(as_user, db_session, sport, word):  # noqa: F811
    url = await _create(as_user, sport=sport, tri_format="M")
    page = await as_user.get(url)
    assert page.status_code == 200 and word in page.text and "Ma course" in page.text
    assert ("Ajouter le GPX" in page.text) is (sport != "tri")
    listed = (await as_user.get("/simulator")).text
    assert url in listed and "Estimation indisponible" not in listed
    rid = int(url.rsplit("/", 1)[1])
    assert (await db_session.get(Route, rid)).course_json is None
    await as_user.delete(f"/api/simulator/routes/{rid}")
    assert (await as_user.get(url)).status_code == 404


async def test_a_refusal_stays_in_the_form(as_user, db_session):  # noqa: F811
    r = await as_user.post("/partials/simulator/course", data={"sport": "trail", "name": "", "race_date": day(9), "km": "1"})
    assert r.status_code == 200 and "Donne un nom" in r.text
    assert (await db_session.execute(select(Route))).first() is None


async def test_the_page_changes_the_race_and_its_objective(as_user, db_session):  # noqa: F811
    url = await _create(as_user, sport="tri", tri_format="M")
    rid = int(url.rsplit("/", 1)[1])
    r = await as_user.post(f"/api/simulator/routes/{rid}/course", data={
        "sport": "tri", "name": "Le L", "race_date": day(70), "tri_format": "L", "h": "5", "min": "30"})
    assert r.status_code == 204
    route = await db_session.get(Route, rid)
    assert (route.name, route.total_distance_km, route.target_time_s) == ("Le L", 103, 19800)
    assert "5h30" in (await as_user.get(url)).text and "5h30" in (await as_user.get("/simulator")).text


async def test_the_gpx_added_later_makes_the_full_plan(as_user, db_session):  # noqa: F811
    url = await _create(as_user, sport="road")
    rid = int(url.rsplit("/", 1)[1])
    wpt = '<wpt lat="45.99" lon="6.1"><name>Ravito</name></wpt>'
    r = await as_user.post(f"/api/simulator/routes/{rid}/reimport", files={"gpx_file": ("a.gpx", gpx(wpt), "application/gpx+xml")})
    assert r.status_code == 204, r.text
    page = await as_user.get(url)
    assert page.status_code == 200 and 'id="simulator-root"' in page.text and "Ma course" in page.text
    points = (await db_session.execute(select(RouteCheckpoint.name).where(RouteCheckpoint.route_id == rid))).scalars().all()
    assert points == ["Ravito"]
    # the page saves its sport back
    r = await as_user.post("/api/simulator/routes", data={"route_id": rid, "name": "Ma course", "sport_type": "road"})
    assert r.status_code == 200 and (await db_session.get(Route, rid)).sport_type == "road"


async def test_a_cycling_gpx_gives_the_figures_and_the_profile(as_user, db_session):  # noqa: F811
    file = {"gpx_file": ("a.gpx", gpx(), "application/gpx+xml")}
    r = await as_user.post("/partials/simulator/gpx-upload", files=file, data={"sport": "velo", "name": "Cyclo", "race_date": day(50)})
    assert r.status_code == 204, r.text
    url = r.headers["HX-Redirect"]
    route = await db_session.get(Route, int(url.rsplit("/", 1)[1]))
    assert route.course_json is None and route.race_date == day(50) and route.name == "Cyclo"
    assert 19 < route.total_distance_km < 21 and 2 < len(route.params_json["profile"]) <= 101
    assert "Profil du parcours" in (await as_user.get(url)).text


async def test_the_gpx_keeps_the_name_day_and_sport_of_the_form(as_user, db_session):  # noqa: F811
    file = {"gpx_file": ("a.gpx", gpx(), "application/gpx+xml")}
    r = await as_user.post("/partials/simulator/gpx-upload", files=file, data={"sport": "road", "name": "", "race_date": day(50)})
    route = await db_session.get(Route, int(r.headers["HX-Redirect"].rsplit("/", 1)[1]))
    assert (route.name, route.sport_type, route.race_date) == ("Trace", "road", day(50)) and route.course_json


async def test_the_ride_of_the_day_is_the_result(as_user, db_session, test_user):  # noqa: F811
    route = Route(user_id=test_user.id, name="Cyclo", sport_type="velo", total_distance_km=100, total_elevation_gain=0,
                  race_date=day(-3), start_hour=8, target_time_s=4 * 3600, params_json={"target_v": 2})
    act = Activity(user_id=test_user.id, strava_activity_id=77, name="La cyclo", sport_type="Ride", distance=101000,
                   start_date=datetime.now(UTC).replace(hour=8) - timedelta(days=3), moving_time=13800, elapsed_time=14100,
                   raw_data={"utc_offset": 0})
    db_session.add_all([route, act])
    await db_session.flush()
    assert "La cyclo" in (await as_user.get(f"/simulator/routes/{route.id}")).text
    assert route.result_activity_id == act.id
    r = await as_user.post(f"/api/simulator/routes/{route.id}/result/clear")
    assert r.status_code == 204 and r.headers["HX-Redirect"]
    assert "La cyclo" not in (await as_user.get(f"/simulator/routes/{route.id}")).text
    # chosen on purpose from the activity's page: linked again
    assert "La cyclo" in (await as_user.get(f"/simulator/routes/{route.id}?compare={act.id}")).text


async def test_coaching_reads_them(as_user, db_session, test_user):  # noqa: F811
    for sport in pr.SPORTS:
        await _create(as_user, sport=sport, tri_format="L", name=sport)
    today = datetime.now(UTC).date()
    assert {r.name for r in await co.goal_options(db_session, test_user.id, today, None)} == {"trail", "road", "velo"}
    routes = await rp.load_races(db_session, test_user.id, today)
    tri = next(r for r in routes if r.name == "tri")
    clock = await co.clock(db_session, test_user)
    [(occasion, _)] = ce._on_the_way([tri], {}, {}, clock, today, cp.Goal(), None, set(), set())
    assert occasion.kind == cp.OCCASION_RACE and occasion.minutes > 300  # its format, not 113 km run
