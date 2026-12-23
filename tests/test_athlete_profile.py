"""Santé › Forces et faiblesses (app/services/athlete_profile.py, docs/forces-faiblesses.md)."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from app.models.activity import Activity
from app.models.lactate import LactateTest
from app.services import athlete_profile as ap
from app.services import coaching_pace as pace
from app.services import coaching_plan as cp
from tests.test_mobile import login

TODAY = date(2026, 12, 17)


def critical(d_prime):
    return pace.Critical(cs=3.8, d_prime=d_prime, points=(), runs=30)


def splits(early_hr, late_hr, km=18, sec=330, grade=0.0):
    """km splits of an even run whose HR goes linearly from early_hr to late_hr."""
    return tuple((sec / 60, 1.0, early_hr + (late_hr - early_hr) * i / (km - 1), grade) for i in range(km))


def run(splits_, start=TODAY - timedelta(days=3), minutes=100, hr=150, **kw):
    base = dict(sport="Run", minutes=minutes, day=start, start=datetime.combine(start, datetime.min.time(),
                tzinfo=timezone.utc), hr=hr, indoor=False, feels=12.0, temp=None, splits=splits_)
    base.update(kw)
    return SimpleNamespace(**base)


def test_the_references_are_the_papers():
    assert (ap.D_PRIME_LOW, ap.D_PRIME_HIGH) == (96, 185)  # Smyth & Muniz-Pumares 2020, both sexes ± 1 SD
    assert (ap.ONSET, ap.HIGH) == (1.025, 1.10)  # Smyth 2022


def test_d_prime_is_placed_against_both_sexes():
    assert ap.speed_reserve(critical(200)).verdict == ap.FORCE
    assert ap.speed_reserve(critical(140)).verdict == ap.MOYENNE
    assert ap.speed_reserve(critical(170)).verdict == ap.MOYENNE  # above the men's + 1 SD only
    assert ap.speed_reserve(critical(80)).verdict == ap.FAIBLESSE
    q = ap.speed_reserve(None)
    assert q.verdict is None and q.missing


def test_decoupling_is_the_late_over_the_early_cost():
    assert abs(ap.decoupling(splits(140, 140)) - 1.0) < 1e-9
    ratio = ap.decoupling(splits(140, 160))
    assert 1.08 < ratio < 1.14
    # the first 10 min are left out, and so are the hills
    hilly = tuple(s if i % 2 else (s[0], s[1], s[2], 0.05) for i, s in enumerate(splits(140, 140)))
    assert abs(ap.decoupling(hilly) - 1.0) < 1e-9
    assert ap.decoupling(splits(140, 160, km=5)) is None  # too short for two thirds of 2 km
    assert ap.decoupling(()) is None


def test_durability_needs_three_long_runs_and_reads_their_median():
    steady = [run(splits(140, 141)) for _ in range(3)]
    assert ap.durability(steady).verdict == ap.FORCE
    drifting = [run(splits(140, 165)) for _ in range(3)]
    assert ap.durability(drifting).verdict == ap.FAIBLESSE
    middle = [run(splits(140, 148)) for _ in range(3)]
    assert ap.durability(middle).verdict == ap.MOYENNE
    q = ap.durability(steady[:2])
    assert q.verdict is None and "(2 pour" in q.missing


def test_long_runs_leave_out_short_hot_indoor_and_old_runs():
    keep = run(splits(140, 141))
    out = [run(splits(140, 141), minutes=60), run(splits(140, 141), feels=28.0),
           run(splits(140, 141), indoor=True), run(splits(140, 141), start=TODAY - timedelta(days=200)),
           run(splits(140, 141), sport="Ride")]
    assert ap.long_runs([keep, *out], TODAY) == [keep]


def test_habit_follows_the_coaching_level():
    assert ap.habit(cp.Level(cp.ENTRAINE, 11, 10, 300, 100)).verdict == ap.FORCE
    assert ap.habit(cp.Level(cp.REGULIER, 10, 3, 150, 80)).verdict == ap.MOYENNE
    assert ap.habit(cp.Level(cp.DEBUTANT, 4, 0, 40, 40)).verdict == ap.FAIBLESSE
    assert ap.habit(cp.Level(cp.REGULIER, history=False)).verdict is None


def test_lactate_is_shown_never_rated():
    assert ap.lactate(0, None).verdict is None and ap.lactate(0, None).missing
    q = ap.lactate(2, date(2026, 12, 1))
    assert q.verdict is None and q.value == "Dernier test le 1 déc. 2026"


async def test_santé_no_longer_shows_the_matrix(client, db_session, test_user):
    # owner, 2026-12-18: « Force est pas terrible retire »
    login(client, test_user)
    r = await client.get("/sante")
    assert r.status_code == 200 and 'id="forces-faiblesses"' not in r.text and "Forces et faiblesses" not in r.text


async def test_the_page_places_the_athlete_s_long_runs(client, db_session, test_user, same_today):
    for k in range(3):
        day = same_today - timedelta(days=2 + 7 * k)
        db_session.add(Activity(
            user_id=test_user.id, sport_type="Run", name="Longue", strava_activity_id=900 + k,
            start_date=datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8),
            distance=18000.0, moving_time=18 * 330, elapsed_time=18 * 330, total_elevation_gain=10.0,
            average_speed=1000 / 330, average_heartrate=145.0, max_heartrate=160.0, raw_data={},
            splits_metric=[{"distance": 1000, "moving_time": 330, "average_heartrate": 140 + i,
                            "elevation_difference": 0} for i in range(18)]))
    db_session.add(LactateTest(user_id=test_user.id, tested_on=same_today, mode="pace", device="x",
                               protocol="y", notes="", stages=[]))
    await db_session.flush()
    text = " ".join(f"{q.name} {q.value}" for q in (await ap.for_athlete(db_session, test_user.id)).qualities)
    assert "Endurance sur la durée" in text and "sur 3 sorties" in text
    assert "Dernier test le" in text


async def test_regularity_reads_coaching_s_history_and_unmeasured_items_keep_their_reference(
        client, db_session, test_user, same_today):
    for k in range(10):  # treadmill runs only: Coaching counts them, so does the profile
        day = same_today - timedelta(days=7 * (k + 1))
        db_session.add(Activity(
            user_id=test_user.id, sport_type="VirtualRun", name="Tapis", strava_activity_id=700 + k,
            start_date=datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8),
            distance=8000.0, moving_time=2700, elapsed_time=2700, raw_data={}))
    await db_session.flush()
    qualities = (await ap.for_athlete(db_session, test_user.id)).qualities
    assert any("semaines courues sur 12" in q.value for q in qualities)
    assert all(q.reference for q in qualities if q.verdict is None)


async def test_the_first_address_leads_to_the_santé_panel(client, test_user):
    login(client, test_user)
    r = await client.get("/sante/profil", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/sante"


def test_speed_reserve_reads_the_athlete_sex():
    """Smyth & Muniz-Pumares 2020, ± 1 SD of the athlete's own sex: men 133 ± 37 m, women 144 ± 41 m."""
    assert ap.speed_reserve(critical(175), "M").verdict == ap.FORCE  # above 170 m
    assert ap.speed_reserve(critical(175), "F").verdict == ap.MOYENNE  # under 185 m
    assert ap.speed_reserve(critical(100), "F").verdict == ap.FAIBLESSE  # under 103 m
    assert ap.speed_reserve(critical(100), "M").verdict == ap.MOYENNE  # above 96 m
    assert ap.speed_reserve(critical(175), None).verdict == ap.MOYENNE  # unsaid: both bounds
