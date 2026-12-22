"""Santé › Réserve D′: the balance of the reserve above critical speed along the last hard run (Skiba et al. 2015,
differential form; Vassallo et al. 2020 in running), computed from the watch's streams only."""
import math
from datetime import datetime, timedelta, timezone

import pytest

from app.services import d_prime as dp

CS, D0 = 4.0, 150.0


def stream(blocks):
    """times and distances, one sample a second, from [(seconds, speed m/s), …]."""
    t, d = [0], [0.0]
    for seconds, v in blocks:
        for _ in range(seconds):
            t.append(t[-1] + 1)
            d.append(d[-1] + v)
    return t, d


def test_above_cs_the_reserve_falls_by_the_distance_beyond_cs():
    t, d = stream([(100, 5.0)])  # 1 m/s over CS for 100 s: 100 m of 150
    b = dp.balance(dp.speeds(t, d), CS, D0)
    # the first 10 s read a speed built from the start: the fall is 100 m less what the smoothing delays (none here)
    assert b.lowest == pytest.approx(100 * (D0 - 100) / D0, abs=0.5)


def test_below_cs_it_comes_back_exponentially():
    t, d = stream([(100, 5.0), (300, 2.0)])
    b = dp.balance(dp.speeds(t, d), CS, D0)
    spent = 100.0
    left = D0 - spent * math.exp(-(CS - 2.0) * 300 / D0)
    assert b.share[-1] == pytest.approx(100 * left / D0, abs=1.5)
    # the 10-s smoothing keeps a few seconds over CS after the change of pace: a little more is spent
    assert b.lowest == pytest.approx(100 * (D0 - spent) / D0, abs=1.5) and b.lowest <= 100 * (D0 - spent) / D0


def test_intervals_count_their_efforts_and_may_go_under_zero():
    t, d = stream([(60, 2.5)] + [(90, 5.5), (120, 2.5)] * 5)
    b = dp.balance(dp.speeds(t, d), CS, D0)
    assert b.dips == 5 and b.lowest < 20
    t, d = stream([(200, 5.0)])  # 200 m beyond CS: more than D′₀
    under = dp.balance(dp.speeds(t, d), CS, D0)
    assert under.lowest < 0 and "sous zéro" in dp.verdict(under.lowest)
    assert "presque entièrement" in dp.verdict(5) and "Il te restait 40" in dp.verdict(40.2)


def test_a_bad_stream_is_left_out_and_a_pause_is_rest():
    assert dp.speeds([0, 1, 2], [0, 5, 3]) is None, "distance going back"
    assert dp.speeds([0, 1, 2], [0, 5, 30]) is None, "a GPS jump"
    assert dp.speeds([0], [0]) is None and dp.speeds(None, None) is None
    steps = dp.speeds([0, 1, 121, 122], [0, 4, 8, 12])
    assert steps[1] == (120, 0.0), "a 2-min gap: spent at rest"


def test_card():
    assert dp.card(None) == {"ready": False}
    t, d = stream([(60, 2.5)] + [(90, 5.5), (120, 2.5)] * 3)
    b = dp.balance(dp.speeds(t, d), CS, D0)
    c = dp.card(dp.Run(datetime(2026, 12, 18).date(), 1, 8.4, b, CS, D0))
    assert c["ready"] and c["day"] == "18/12" and c["km"] == "8,4" and c["dips"] == 3 and c["d0"] == "150"
    assert len(c["chart"]["minutes"]) == len(c["chart"]["share"]) == len(c["chart"]["titles"])
    assert "\u00a0:" in c["verdict"] or "\u202f%" in c["verdict"]


async def test_santé_shows_the_card(client, db_session, test_user, same_today, monkeypatch):
    from app.models.activity import Activity
    from app.services import coaching_pace as cpace
    from app.services import runner_form
    from tests.test_mobile import login

    async def critical(db, user_id, day, **k):
        return cpace.Critical(cs=CS, d_prime=D0, points=(), runs=30)

    monkeypatch.setattr(cpace, "for_athlete", critical)
    t, d = stream([(600, 2.8)] + [(90, 5.5), (120, 2.5)] * 6 + [(600, 2.8)])
    day = same_today - timedelta(days=3)
    db_session.add(Activity(
        user_id=test_user.id, sport_type="Run", name="Fractionné", strava_activity_id=4242,
        start_date=datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8),
        distance=d[-1], moving_time=t[-1], elapsed_time=t[-1], total_elevation_gain=5.0,
        average_speed=d[-1] / t[-1], average_heartrate=150.0, max_heartrate=180.0, raw_data={},
        streams_data={"time": t, "distance": d}))
    await db_session.flush()
    runner_form.forget()
    dp.forget()
    login(client, test_user)
    r = await client.get("/sante")
    assert r.status_code == 200 and 'id="reserve-d-prime"' in r.text and "6 efforts" in r.text
    assert 'data-ec="reserve"' in r.text
