"""One outing counted once, whatever recorded it; a measured weight before a typed one; no value the source could not
know (24 Dec 2026, « Vérifie que les données qui viennent de toutes les apps sont propres, normalisées et utilisables »).
The figures are those of real recordings."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models.health import HealthMetric
from app.models.mobile import MobileDaily
from app.services import mcp_context, sante_daily
from app.services.activity_dedupe import duplicate_representatives
from app.services.coros_parse import without_total
from app.services.health_sources import select_metrics

D = date(2026, 12, 23)
T = datetime(2026, 12, 23, 17, 0, tzinfo=timezone.utc)


def act(id, sport, start_s, metres, moving, elapsed=None, hr=130.0):
    return SimpleNamespace(id=id, sport_type=sport, start_date=T + timedelta(seconds=start_s), distance=metres,
                           moving_time=moving, elapsed_time=elapsed or moving, average_heartrate=hr, splits_metric=None)


@pytest.mark.parametrize("watch, virtual", [
    (act(1, "Ride", 0, 58448, 4452), act(2, "VirtualRide", 357, 34019, 3752, 4114)),  # six minutes apart, 34 km or 58
    (act(1, "Ride", 60, 42980, 9930), act(2, "VirtualRide", 90, 51139, 5472, 5492)),  # the watch left running
    (act(1, "Ride", 700, 49075, 7188), act(2, "VirtualRide", 0, 64406, 6784, 7875)),
])
def test_a_home_trainer_ride_recorded_twice_counts_once_as_the_platform_says(watch, virtual):
    assert duplicate_representatives([watch, virtual]) == {1: 2}


def test_the_copy_with_a_heart_rate_still_wins():
    assert duplicate_representatives([act(1, "Ride", 0, 30000, 3600), act(2, "VirtualRide", 0, 40000, 3600, hr=None)]) == {2: 1}


@pytest.mark.parametrize("a, b", [
    (act(1, "Ride", 0, 20000, 2700), act(2, "Ride", 2800, 20000, 2700)),  # there and back
    (act(1, "Ride", 0, 20418, 2778, 8454), act(2, "Run", 2000, 12615, 2887, 4520)),  # a run while the ride is paused
    (act(1, "TrailRun", 0, 8057, 5828, 6572), act(2, "TrailRun", 600, 1400, 500)),  # a piece inside another recording
    (act(1, "Swim", 0, 2000, 2400), act(2, "Yoga", 300, 0, 2400)),
])
def test_two_real_sessions_stay_two(a, b):
    assert duplicate_representatives([a, b]) == {}


def test_every_total_among_the_laps_goes():
    laps = [{"distance": 50000.0, "moving_time": 20000}, {"distance": 86300.0, "moving_time": 36400},
            {"distance": 148151.0, "moving_time": 60807}, {"distance": 148069.0, "moving_time": 60789},
            {"distance": 11770.0, "moving_time": 4335}]
    assert [x["distance"] for x in without_total(laps, 148150.0)] == [50000.0, 86300.0, 11770.0]
    short = [{"distance": 311.0, "moving_time": 103}, {"distance": 8500.0, "moving_time": 2800}]
    assert without_total(short, 8500.0) == short  # one lap alone does not tell the session: nothing dropped


def weight(source, kg, **details):
    return HealthMetric(user_id=1, date=D, metric="weight", value=kg, source=source, details=details)


def test_a_weigh_in_comes_before_the_weight_of_a_profile():
    profile = weight("WHOOP", 74.0, profile=True, read_at="2026-12-23T19:38:37+00:00")
    morning = weight("Withings", 75.4, measured_at="2026-12-23T06:41:53+00:00")
    noon = weight("Garmin", 75.04, measured_at="2026-12-23T13:41:53+00:00")
    assert select_metrics([profile, morning, noon])[D, "weight"] is noon
    assert select_metrics([profile])[D, "weight"] is profile


async def test_the_page_draws_weigh_ins_only_and_no_day_read_in_a_workout(db_session, test_user):
    for row in (weight("WHOOP", 74.0, profile=True), HealthMetric(
            date=D - timedelta(days=1), metric="weight", value=75.04, source="Withings",
            details={"measured_at": "2026-12-22T07:00:00+00:00"})):
        row.user_id = test_user.id
        db_session.add(row)
    for day, bpm in ((D, 147.2), (D - timedelta(days=1), 62.0)):
        db_session.add(MobileDaily(user_id=test_user.id, platform="ios", date=day, metric="hr_day", value=bpm,
                                   sources=["WHOOP"]))
    await db_session.commit()
    _, rows = await sante_daily._context(db_session, test_user.id, D, T, timezone.utc, 30)
    assert [r.value for r in rows if r.metric == "weight"] == [75.04]
    assert [r.value for r in rows if r.metric == "hr_day"] == [62.0]


def test_a_gps_jump_is_no_top_speed():
    assert "max_speed_mps" not in mcp_context.cleaned({"sport": "Run", "max_speed_mps": 18.7})
    assert mcp_context.cleaned({"sport": "Ride", "max_speed_mps": 18.7})["max_speed_mps"] == 18.7
