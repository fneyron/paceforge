"""Santé › Après l'effort (app/services/fatigue_decay.py, docs/recuperation-apres-effort.md)."""
import math
import random
from datetime import date, datetime, timedelta, timezone

import pytest

from app.services import fatigue_decay as fd

TODAY = date(2026, 12, 21)


def history(tau=3.0, share=0.3, days=455, seed=4, missing=0.1):
    """(load, nights): an athlete whose HRV falls with a load decaying with `tau`, `share` of its variance (0: not
    at all), the rest the nights' own noise, slightly alike from one to the next."""
    rng = random.Random(seed)
    load = [(0, 60, 90, 50, 0, 70, 130)[i % 7] * rng.lognormvariate(0, 0.35) * (rng.random() > 0.12)
            + (rng.uniform(200, 600) if rng.random() < 1 / 45 else 0) for i in range(days)]
    wave = fd.waves(load, tau)
    mean = sum(wave) / days
    sd = (sum((x - mean) ** 2 for x in wave) / days) ** 0.5
    noise, nights = 0.0, []
    for i in range(days):
        noise = 0.3 * noise + rng.gauss(0, 0.95)
        z = -(share ** 0.5) * (wave[i] - mean) / sd + (1 - share) ** 0.5 * noise
        nights.append(70 * math.exp(0.12 * z) if i >= fd.WARM_DAYS and rng.random() > missing else None)
    return load, nights


def test_a_wave_never_reads_its_own_day():
    w = fd.waves([0, 0, 100, 0, 0], 3.0)
    start = 20.0  # the mean: where it starts
    assert w[0] == start and w[1] == pytest.approx(start * math.exp(-1 / 3))
    assert w[2] < w[1] and w[3] > w[2]  # the third day's load shows on the fourth morning


def test_the_nights_are_read_against_their_own_past_only():
    values = [70.0] * 30 + [None] + [35.0]
    z = fd.residuals(values)
    assert z[:fd.BASE_MIN] == [None] * fd.BASE_MIN and z[20] == pytest.approx(0) and z[30] is None
    assert z[31] == pytest.approx(math.log(0.5))
    assert fd.residuals(values + [500.0])[:32] == z  # a later night changes nothing before it
    assert fd.against_usual([5.0] * 80) == pytest.approx([0.0] * 80, abs=1e-9)


def test_the_skill_is_the_plain_computation():
    """The running sums give what fitting and scoring fold by fold does."""
    rng = random.Random(1)
    xs = [[rng.gauss(0, 1) for _ in range(80)] for _ in range(3)]
    y = [-0.5 * u + rng.gauss(0, 1) for u in xs[1]]
    model = null = 0.0
    for a, b in ((40, 50), (50, 60), (60, 70), (70, 80)):
        best = None
        my = sum(y[:a]) / a
        for x in xs:
            mx = sum(x[:a]) / a
            slope = min(0.0, sum((u - mx) * (v - my) for u, v in zip(x[:a], y)) / sum((u - mx) ** 2 for u in x[:a]))
            rss = sum((v - my - slope * (u - mx)) ** 2 for u, v in zip(x[:a], y))
            if best is None or rss < best[0]:
                best = (rss, x, slope, my - slope * mx)
        model += sum((y[i] - best[3] - best[2] * best[1][i]) ** 2 for i in range(a, b))
        null += sum((y[i] - my) ** 2 for i in range(a, b))
    assert fd._skill(xs, y) == pytest.approx(1 - model / null)


@pytest.mark.parametrize("tau", [2.0, 4.0])
def test_the_athletes_own_constant_is_found(tau):
    f = fd.fit(*history(tau=tau))
    assert f is not None and f.low <= tau <= f.high and tau / 2 <= f.tau <= tau * 2


def test_nights_that_do_not_follow_the_load_give_nothing():
    assert [fd.fit(*history(share=0.0, seed=s)) for s in range(12)] == [None] * 12


def test_a_vfc_that_rises_with_the_load_gives_nothing():
    load, nights = history()
    assert fd.fit(load, [4900 / v if v else None for v in nights]) is None


def test_too_few_nights_or_no_load():
    load, nights = history(days=fd.WARM_DAYS + 150)
    assert fd.fit(load, nights) is None
    assert fd.fit([0.0] * 455, history()[1]) is None
    with pytest.raises(ValueError):
        fd.fit([1.0], [])


def test_the_card():
    assert fd.card(None, 5) is None
    assert fd.card(None, 100) == {"ready": False, "nights": 100, "need": 194}
    assert fd.card(None, 300)["nights"] is None
    c = fd.card(fd.Fit(3.0, 2.0, 5.0, 300), 300)
    assert (c["days"], c["low"], c["high"]) == (5, 3, 8)
    assert c["chart"]["left"][0] == 100 and c["chart"]["left"][5] == 19
    assert c["chart"]["titles"][1] == "1 jour après : il en reste 72 % (61 à 82 %)"
    assert all(a <= m <= b for a, m, b in zip(c["chart"]["low"], c["chart"]["left"], c["chart"]["high"]))


async def test_the_page_shows_it(client, db_session, test_user, same_today):
    from app.models.activity import Activity
    from app.models.health import HealthMetric
    from app.services.health import HRV_METHOD
    from tests.test_mobile import login

    test_user.max_heart_rate = 190
    load, nights = history(share=0.5)
    first = same_today - timedelta(days=len(load) - 1)
    for i, (x, v) in enumerate(zip(load, nights)):
        day = first + timedelta(days=i)
        if x > 5:
            s = int(x * 60)
            db_session.add(Activity(
                user_id=test_user.id, sport_type="Run", name="Footing", strava_activity_id=5000 + i,
                start_date=datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8),
                distance=s * 3.0, moving_time=s, elapsed_time=s, total_elevation_gain=5.0, average_speed=3.0,
                average_heartrate=140.0, max_heartrate=150.0, raw_data={"utc_offset": 0}))
        if v:
            db_session.add(HealthMetric(user_id=test_user.id, metric="hrv", date=day, value=v, source="COROS",
                                        details={"method": HRV_METHOD}))
    await db_session.flush()
    fd.forget()
    login(client, test_user)
    r = await client.get("/sante")
    assert r.status_code == 200 and 'id="apres-effort"' in r.text
    assert "pour effacer 80 % d’une charge" in r.text and 'data-ec="decay"' in r.text
