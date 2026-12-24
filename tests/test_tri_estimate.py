"""A triathlon's possible time (services/tri_estimate)."""
from datetime import UTC, datetime, time, timedelta

import pytest

from app.models.activity import Activity
from app.models.route import Route
from app.services import coaching_pace as cpace
from app.services import plain_race as pr
from app.services import tri_estimate as te
from tests.test_cycling_flag import as_user  # noqa: F401 - the fixture
from tests.test_runner_form import _efforts


def critical(cs: float) -> cpace.Critical:
    return cpace.Critical(cs=cs, d_prime=150.0, points=(), runs=30)


def test_the_run_is_slower_off_the_bike():
    c = critical(4.0)
    assert te.run_s(c, 10) / te.run_alone_s(c, 10) == pytest.approx(1.0616, abs=1e-3)
    assert te.run_s(c, 42.195) / te.run_alone_s(c, 42.195) == pytest.approx(257 / 193.9)
    times = [te.run_s(c, km) for km in (1.5, 5, 10, 18, 20, 21.1, 21.2, 30, 42.2, 60)]
    assert times == sorted(times)


def test_the_finishers_level_gives_their_times():
    """An athlete who runs the Ironman's marathon in the mean time swims and rides in the mean times."""
    lo, hi = 1.5, 6.5
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if te.run_s(critical(mid), 42.195) > 290.08 * 60 else (lo, mid)
    got = te.compute(te.IRON, critical(lo), [], [], "M")
    assert got["total_s"] / 3600 == pytest.approx(12.63, abs=0.02)  # 12:37:49 (PMC11458036)
    assert got["low_s"] < got["total_s"] < got["high_s"]


def test_every_format_grows_and_a_faster_runner_is_faster():
    order = [te.compute(pr.TRI_FORMATS[k][1:], critical(4.0), [], [])["total_s"] for k in ("XS", "S", "M", "T100", "XL", "XXL")]
    assert order == sorted(order)
    assert te.compute((1.5, 40, 10), critical(4.6), [], [])["total_s"] < order[2]


def test_the_athletes_own_outings_come_first():
    legs = (1.9, 90, 21.1)
    got = te.compute(legs, critical(4.0), [(40, 4800), (10, 900), (60, 3600)], [(1.5, 1800), (0.1, 60)])
    swim, bike, _ = got["legs"]
    assert swim["own"] and swim["s"] == pytest.approx(1800 * (1.9 / 1.5) ** te.SWIM_B)
    assert bike["own"] and bike["s"] == pytest.approx(4800 * (90 / 40) ** te.BIKE_B)  # too short, and too fast: left out
    guess = te.compute(legs, critical(4.0), [], [])
    assert not guess["legs"][0]["own"] and not guess["legs"][1]["own"]


def test_the_distances_typed():
    base = {"sport": "tri", "name": "A", "race_date": "2027-06-12", "tri_format": "autre"}
    day = datetime(2026, 12, 24).date()
    got = pr.clean({**base, "leg_swim": "2,5", "leg_bike": "112", "leg_run": "26"}, day)
    assert got["params_json"] == {"legs": [2.5, 112, 26]} and got["total_distance_km"] == 140.5
    for bad in ({}, {"leg_swim": "1900", "leg_bike": "90", "leg_run": "21"}, {"leg_swim": "nan", "leg_bike": "9", "leg_run": "2"}):
        with pytest.raises(pr.Invalid):
            pr.clean({**base, **bad}, day)


def test_the_first_triathlons_keep_their_distances():
    """« L » and « XL » of 24 Dec 2026 were stored by their total only."""
    assert pr.tri_legs(Route(total_distance_km=113)).label == "Half" and pr.tri_legs(Route(total_distance_km=226)).label == "XXL"


async def test_the_page_and_the_list_show_it(as_user, db_session, test_user):  # noqa: F811
    data = {"sport": "tri", "name": "Le tri", "race_date": (datetime.now(UTC).date() + timedelta(days=60)).isoformat(),
            "tri_format": "autre", "leg_swim": "1,2", "leg_bike": "55", "leg_run": "12"}
    r = await as_user.post("/partials/simulator/course", data=data)
    url = r.headers["HX-Redirect"]
    page = (await as_user.get(url)).text
    assert "Estimation" not in page and "1,2 km" in page and 'value="1,2"' in page
    today = datetime.now(UTC).date()
    for i in range(1, 60, 2):
        db_session.add(Activity(user_id=test_user.id, strava_activity_id=50000 + i, name="Sortie", sport_type="Run",
                                start_date=datetime.combine(today - timedelta(days=i), time(7), UTC), distance=10000,
                                moving_time=2700, elapsed_time=2700, raw_data={"utc_offset": 0}, best_efforts=_efforts(4.0)))
    db_session.add(Activity(user_id=test_user.id, strava_activity_id=9, name="Vélo", sport_type="Ride", distance=50000,
                            start_date=datetime.combine(today - timedelta(days=5), time(7), UTC), moving_time=6300,
                            elapsed_time=6400, total_elevation_gain=200, raw_data={"utc_offset": 0}))
    await db_session.flush()
    cpace.forget()
    page = (await as_user.get(url)).text
    assert "Estimation" in page and "entre " in page
    assert "en natation : temps moyen" in page and "ni en vélo" not in page
    assert "Estimation" in (await as_user.get("/simulator")).text
    # another format: the distances typed go
    rid = int(url.rsplit("/", 1)[1])
    await as_user.post(f"/api/simulator/routes/{rid}/course", data={**data, "tri_format": "M"})
    route = await db_session.get(Route, rid)
    assert route.params_json["legs"] == [1.5, 40, 10] and route.total_distance_km == 51.5
